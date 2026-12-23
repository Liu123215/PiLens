"""Optional, isolated browser acceptance suite. No API key or real hardware required."""

import csv
import json
import os
import shutil
import sys
import tempfile
import threading
import zipfile
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from robot.assistant import Copilot
from robot.history import Journal
from robot.host import Host
from robot.lidar import publish
from robot.station import Station, assets
from robot.transport import Server


def file_data(value):
    return dict(
        name="file.json",
        mimeType="application/json",
        buffer=json.dumps(value, ensure_ascii=False).encode(),
    )


class MockLens(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        if (
            self.path != "/frame"
            or self.headers.get("X-Pi") != "1"
            or json.loads(self.rfile.read(int(self.headers["Content-Length"]))) != {"detect": True}
        ):
            return self.send_error(400)
        self.server.calls += 1
        payload = json.dumps(
            dict(
                detected=True,
                source="模拟 PiLens",
                image=self.server.test_jpeg,
                boxes=[dict(xy=[30, 28, 120, 76], name="test", score=0.91)],
            )
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


@contextmanager
def lens_fixture():
    with ThreadingHTTPServer(("127.0.0.1", 0), MockLens) as server:
        server.calls = 0
        worker = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        worker.start()
        try:
            yield server
        finally:
            server.shutdown()
            worker.join()


def exercise_stale_requests(page, origin):
    # A second, independent console changes the route during a confirmation.
    page.click("#run")
    expect(page.locator("#confirm")).to_be_visible()
    other = page.context.new_page()
    try:
        other.goto(origin)
        expect(other.locator("#run")).to_be_enabled()
        other.click("#boxTool")
        rect = other.locator("#map").bounding_box()
        other.mouse.click(rect["x"] + rect["width"] / 2 - 54, rect["y"] + rect["height"] / 2)
        expect(page.locator("#clearBoxes")).to_be_visible()
        page.click("#confirmYes")
        expect(page.locator("#toast")).to_contain_text("重新核对")
        expect(page.locator("#mapMode")).to_have_text("待命")
        other.click("#clearBoxes")
        expect(page.locator("#clearBoxes")).not_to_be_visible()
    finally:
        other.close()
    # Let the pause on pagehide reach the server ahead of a delayed start.
    held = []

    def hold_start(route):
        if route.request.post_data_json.get("action") == "start":
            held.append(route)
        else:
            route.continue_()

    pattern = "**/api/command"
    page.route(pattern, hold_start)
    try:
        page.click("#run")
        with page.expect_request(pattern):
            page.click("#confirmYes")
        page.wait_for_timeout(100)
        assert len(held) == 1
        with page.expect_response(
            lambda r: r.url.endswith("/api/command")
            and r.request.post_data_json.get("action") == "pause"
        ):
            page.evaluate("window.dispatchEvent(new Event('pagehide'))")
        with page.expect_response(
            lambda r: r.url.endswith("/api/command")
            and r.request.post_data_json.get("action") == "start"
        ) as response:
            held[0].continue_()
        assert response.value.status == 400
        expect(page.locator("#mapMode")).to_have_text("待命")
        expect(page.locator("#distance")).to_have_text("0.00")
    finally:
        page.unroute(pattern, hold_start)
    print("PASS: confirmed route invalidation across tabs and delayed start after pagehide")


def exercise_materials(page):
    find = page.locator
    page.click("nav a[href='#extensions']")
    page.click("#bomToggle")
    expect(find("#bomCost")).to_have_text("¥4,092 – ¥10,190")
    expect(find("#bomCount")).to_have_text("32 / 36")
    site = find("[data-material='A01']")
    expect(site).to_contain_text("场地另行询价")
    site.locator("select").select_option("0")
    expect(site).to_contain_text("另核场地")
    expect(find("#bomCount")).to_have_text("33 / 36")
    expect(find("#bomCost")).to_have_text("¥4,092 – ¥10,190")
    site.locator("select").select_option("1")
    expect(find("[data-material='L02'] select")).to_have_count(0)
    find("#bomPhase").select_option("0")
    expect(find("#bomCost")).to_have_text("¥0")
    find("#bomPhase").select_option("1")
    expect(find("#bomCost")).to_have_text("¥845 – ¥1,580")
    find("#bomPhase").select_option("2")
    expect(find("#bomCost")).to_have_text("¥1,470 – ¥2,960")
    find("[data-material='L05'] select").select_option("1")
    find("[data-material='X01'] input").check()
    expect(find("#bomCost")).to_have_text("¥1,490 – ¥3,015")
    find("#bomSearch").fill("L05")
    find("#bomMissing").check()
    expect(find("#bomList article:visible")).to_have_count(1)
    expect(find("#bomCost")).to_have_text("¥1,490 – ¥3,015")
    with page.expect_download() as export:
        page.click("#bomCSV")
    with export.value.path().open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    assert len(rows) == 1
    assert [rows[0][k] for k in ("编号", "当前已有", "待购数量", "小计下限", "小计上限")] == [
        "L05",
        "1",
        "1",
        "15",
        "45",
    ]
    find("#bomSearch").fill("L02")
    expect(find("#bomCSV")).to_be_disabled()
    page.reload()
    page.click("#bomToggle")
    expect(find("[data-material='L05'] select")).to_have_value("1")
    expect(find("[data-material='X01'] input")).to_be_checked()
    expect(find("#bomCost")).to_have_text("¥4,112 – ¥10,245")
    page.click("#bomReset")
    page.click("#confirmYes")
    expect(find("#bomCost")).to_have_text("¥4,092 – ¥10,190")
    find("#bomMissing").check()
    expect(find("#bomList article:visible")).to_have_count(32)
    find("#bomMissing").uncheck()
    print("PASS: phased budgets, inventory, options, filtered CSV, persistence and reset")


def exercise(page, origin, lens, scan_path):
    page.set_default_timeout(4800)
    page.goto(origin)
    find = page.locator
    click = page.click
    expect(find("#run")).to_be_enabled()
    expect(find("#online")).to_contain_text("车端在线")
    expect(find("#stepCount")).to_contain_text("7 个步骤")
    expect(find("#nearest")).to_have_text("1.50")
    exercise_stale_requests(page, origin)
    click("#expand")
    expect(find("#mapPanel")).to_have_class("panel expanded")
    click("#expand")
    expect(find("#estimate")).to_contain_text("预计用时")
    find("#layout").select_option("slalom")
    click("#confirmYes")
    expect(find("#layout")).to_have_value("slalom")
    click("[data-map=front]")
    expect(find("#mapControls")).to_be_hidden()
    expect(find("[data-map=front]")).to_have_class("selected")
    find("#layout").select_option("yard")
    click("#confirmYes")
    expect(find("#layout")).to_have_value("yard")
    find("#layout").select_option("warehouse")
    click("#confirmYes")
    expect(find("#layout")).to_have_value("warehouse")
    click("[data-map=cloud]")
    click("[data-map=route]")
    # Exercise held keyboard, pointer release, and latch in the real web client.
    page.keyboard.down("w")
    expect(find("#speed")).not_to_have_text("0.00")
    page.keyboard.up("w")
    expect(find("#speed")).to_have_text("0.00")
    button = find("[data-dir=left]")
    button.hover()
    page.mouse.down()
    expect(find("#mapMode")).to_have_text("手动")
    page.mouse.up()
    expect(find("#mapMode")).to_have_text("待命")
    click("#reset")
    click("#confirmYes")
    expect(find("#distance")).to_have_text("0.00")
    click("#run")
    click("#confirm [data-emergency]")
    expect(find("#banner")).to_contain_text("急停已锁定")
    expect(find("#phase")).to_have_text("草稿")
    click("#recover")
    click("#confirmYes")
    click("#run")
    click("#confirmYes")
    expect(find("#phase")).to_have_text("执行中")
    expect(find("#layout")).to_be_disabled()
    expect(find("#estimate")).to_contain_text("剩余约")
    expect(find("#speed")).not_to_have_text("0.00")
    click("#run")
    expect(find("#phase")).to_have_text("已暂停")
    click("#run")
    click("#confirmYes")
    expect(find("#phase")).to_have_text("执行中")
    page.keyboard.press("Escape")
    expect(find("#banner")).to_contain_text("急停已锁定")
    expect(find("#speed")).to_have_text("0.00")
    expect(find("#run")).to_be_disabled()
    click("#recover")
    click("#confirmYes")
    expect(find("#phase")).to_have_text("已暂停")
    click("#cancel")
    click("#confirmYes")
    expect(find("#phase")).to_have_text("已取消")
    print("PASS: driving, pause, resume, emergency and cancel")
    click("nav a[href='#copilot']")
    find("#prompt").fill("去 A 点扫描，再回基站")
    click("#send")
    expect(find("#review .good")).to_have_count(4)
    click("#roles button:nth-child(3)")
    expect(find("#messages")).not_to_contain_text("载入草稿")
    click("#roles button:first-child")
    expect(find("#review .good")).to_have_count(4)
    find("#provider").select_option("compatible")
    expect(find("#messages")).not_to_contain_text("载入草稿")
    find("#provider").select_option("offline")
    expect(find("#review .good")).to_have_count(4)
    expect(find("#messages")).to_contain_text("载入草稿")
    expect(find("#run")).to_have_text("再次启动")
    click("#messages .tools button:first-child")
    click("#confirmYes")
    expect(find("#editor")).to_be_visible()
    expect(find("#stepList li")).to_have_count(3)
    click("#pointTool")
    rect = find("#map").bounding_box()
    page.mouse.click(rect["x"] + rect["width"] / 2 - 54, rect["y"] + rect["height"] / 2)
    expect(find("#stepList li")).to_have_count(4)
    click("#pointTool")
    click("#stepList li:last-child button:last-child")
    expect(find("#stepList li")).to_have_count(3)
    find("#actionType").select_option("turn")
    find("#arg").fill("-90")
    click("#addStep")
    expect(find("#stepList li:last-child")).to_contain_text("-90")
    click("#stepList li:last-child button:first-of-type")
    expect(find("#stepList li:nth-child(3)")).to_contain_text("-90")
    with page.expect_download() as dl:
        click("#saveDraft")
    assert json.loads(dl.value.path().read_text())["steps"][2]["degrees"] == -90
    page.reload()
    expect(find("#stepList li")).to_have_count(4)
    find("#draftFile").set_input_files(file_data({"steps": [{"op": "scan"}], "speed": 0.5}))
    expect(find("#stepList li")).to_have_count(1)
    click("#run")
    click("#confirmYes")
    expect(find("#phase")).to_have_text("已完成")
    expect(find("#percent")).to_have_text("100%")
    print("PASS: chat, read-only proposal, map, editor, persistence and scan")
    click("nav a[href='#runs']")
    expect(find("#runList button")).to_have_count(2)
    click("#play")
    with page.expect_download() as record:
        click("#exportRun")
    run = json.loads(record.value.path().read_text())
    assert run["status"] == "completed" and len(run["scans"]) == 1 and len(run["trace"]) > 1
    find("#recordFile").set_input_files(file_data(run))
    expect(find("#runStatus")).to_contain_text("文件")
    expect(find("#traceStats")).to_contain_text("线速度")
    find("#playRate").select_option("4")
    click("#play")
    with page.expect_download() as trace:
        click("#saveTrace")
    csv = trace.value.path().read_text().splitlines()
    assert csv[0].startswith("time_s,x_m,y_m") and len(csv) == len(run["trace"]) + 1
    find("#recordFile").set_input_files(file_data(dict(run, trace=[[0, 1, 1, "bad"]])))
    expect(find("#toast")).to_contain_text("格式不正确")
    expect(find("#runList button")).to_have_count(2)
    find("#recordFile").set_input_files(
        file_data(dict(run, trace=[run["trace"][0], run["trace"][1][:4]]))
    )
    expect(find("#toast")).to_contain_text("格式不正确")
    click("#runScans button")
    expect(find("#scanSource")).to_contain_text("只读")
    click("nav a[href='#runs']")
    expect(find("#runStatus")).to_contain_text("文件")
    click("nav a[href='#sensors']")
    click("#liveScan")
    expect(find("#beams")).to_have_text("180")
    sample = {
        "angle_min": 0,
        "angle_increment": 0.1,
        "range_min": 0.05,
        "range_max": 8,
        "ranges": [1, 2, None],
    }
    find("#scanFile").set_input_files(file_data(sample))
    expect(find("#beams")).to_have_text("3")
    with page.expect_download() as frame:
        click("#saveScan")
    assert json.loads(frame.value.path().read_text()) == sample
    click("#liveScan")
    click("#analyze")
    expect(find("#prediction")).to_contain_text("接近基准")
    for code, title in [("dropout", "缺测"), ("spikes", "跳点"), ("stuck", "固定读数")]:
        click("[data-sample=" + code + "]")
        expect(find("#prediction")).to_contain_text(title)
        expect(find("#scanSource")).to_contain_text("只读")
        click("#liveScan")
    publish(scan_path, sample)
    click("#externalScan")
    expect(find("#beams")).to_have_text("3")
    expect(find("#scanSource")).to_contain_text("外接")
    expect(find("#beams")).to_have_text("0")
    expect(find("#externalInfo")).to_contain_text("1.5 秒内")
    click("#liveScan")
    expect(find("#beams")).to_have_text("180")
    assert lens.calls == 0
    lens.test_jpeg = page.evaluate("""() => {
      let c=document.createElement('canvas'); c.width=160; c.height=90;
      return c.toDataURL('image/jpeg').split(',')[1];
    }""")
    click("#snap")
    expect(find("#cameraHint")).to_contain_text("模拟 PiLens · 1 个目标")
    expect(find("#camera")).to_be_visible()
    assert lens.calls == 1
    assert find("#camera").evaluate("c=>c.width===160&&c.height===90")
    print(
        "PASS: scene switching, on-device classification, expiring external frame and mock camera"
    )
    with page.expect_download() as grid:
        click("#saveGrid")
    with zipfile.ZipFile(grid.value.path()) as bundle:
        assert bundle.testzip() is None and "pilens.pgm" in bundle.namelist()
    click("#showGrid")
    expect(find("#gridSummary")).to_contain_text("已知")
    click("[data-map=route]")
    click("nav a[href='#sensors']")
    click("#toggleSensor")
    click("#confirmYes")
    expect(find("#beams")).to_have_text("0")
    click("#recover")
    expect(find("#beams")).to_have_text("180")
    print("PASS: replay, read-only scan exchange, sensor fault and recovery")
    click("nav a[href='#drive']")
    click("#boxTool")
    rect = find("#map").bounding_box()
    page.mouse.click(rect["x"] + rect["width"] / 2 - 54, rect["y"] + rect["height"] / 2)
    expect(find("#clearBoxes")).to_be_visible()
    click("#clearBoxes")
    expect(find("#clearBoxes")).not_to_be_visible()
    exercise_materials(page)
    for width, height in [
        (320, 700),
        (390, 844),
        (768, 1024),
        (860, 900),
        (1024, 768),
        (1366, 768),
        (1600, 1000),
    ]:
        page.set_viewport_size(dict(width=width, height=height))
        for view in ("drive", "tasks", "copilot", "sensors", "runs", "extensions"):
            click("nav a[href='#" + view + "']")
            page.wait_for_function(
                "v=>document.querySelector('nav [aria-current]').hash==='#'+v", arg=view
            )
            scroll = page.evaluate("document.documentElement.scrollWidth")
            assert scroll <= width + 1, (view, width, scroll)
            assert page.evaluate("window.scrollY") < 2, (view, width)
    print("PASS: dynamic obstacles and 42 viewport/page combinations")


def main():
    with tempfile.TemporaryDirectory() as tmp, lens_fixture() as lens, Host(Journal()) as host:
        scan_path = Path(tmp) / "frame.json"
        station = Station(host, Copilot({}), camera_port=lens.server_port, lidar_file=scan_path)
        with Server(0, station, assets()) as server:
            run(server, lens, scan_path)


def run(server, lens, scan_path):
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as pw:
            chrome = os.getenv("CHROMIUM") or shutil.which("chromium")
            browser = pw.chromium.launch(executable_path=chrome)
            page = browser.new_context(viewport=dict(width=1366, height=850)).new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            try:
                exercise(page, "http://127.0.0.1:" + str(server.server_port), lens, scan_path)
            finally:
                browser.close()
                if errors:
                    raise AssertionError(errors)
    finally:
        server.shutdown()
        worker.join()


if __name__ == "__main__":
    main()
