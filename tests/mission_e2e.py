"""Full real-time patrol across two isolated processes. Optional screenshots and exports."""

import argparse
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import zipfile
from contextlib import ExitStack, contextmanager
from pathlib import Path
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def stop(proc):
    if proc.poll() is None:
        if os.name == "nt":
            proc.terminate()
        else:
            proc.send_signal(signal.SIGINT)
        proc.wait(timeout=6)


@contextmanager
def start(service, port, args, app):
    if app:
        command = [str(app.resolve())] + (["host"] if service == "host" else [])
    else:
        command = ["-m", "robot." + service]
    proc = subprocess.Popen(
        [sys.executable, *command, "--port", str(port), *args],
        cwd=ROOT,
        env={k: v for k, v in os.environ.items() if k != "OPENAI_API_KEY"},
    )
    try:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and proc.poll() is None:
            try:
                with urlopen(f"http://127.0.0.1:{port}/health", timeout=1) as response:
                    data = json.load(response)
                    assert data == dict(
                        service="station" if service == "station" else "rover", simulation=True
                    )
                    break
            except OSError:
                time.sleep(0.04)
        else:
            raise AssertionError(f"{service} did not start")
        yield proc
    finally:
        stop(proc)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Optional folder for screenshots, run and map.")
    parser.add_argument(
        "--app", type=Path, help="Test a built .pyz in place of the source checkout."
    )
    parser.add_argument("--quality-engine", choices=["python", "onnx"], default="python")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
        target = args.output or Path(folder)
        target.mkdir(exist_ok=True, parents=True)
        host_port = free_port()
        options = ["--db", str(Path(folder) / "runs.sqlite3")]
        proc = stack.enter_context(start("host", host_port, options, args.app))
        platform_port = free_port()
        stack.enter_context(
            start(
                "station",
                platform_port,
                ["--host-port", str(host_port), "--quality-engine", args.quality_engine],
                args.app,
            )
        )
        pw = stack.enter_context(sync_playwright())
        browser = pw.chromium.launch(
            executable_path=os.getenv("CHROMIUM") or shutil.which("chromium")
        )
        stack.callback(browser.close)
        page = browser.new_page(viewport={"width": 1440, "height": 960})
        page.set_default_timeout(8000)
        errors = []
        external = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        origin = f"http://127.0.0.1:{platform_port}"
        page.on(
            "request",
            lambda req: external.append(req.url) if not req.url.startswith(origin + "/") else None,
        )
        page.goto(origin + "/")
        f = page.locator
        click = page.click

        def snap(name, full=False):
            if args.output:
                page.evaluate("window.scrollTo(0,0)")
                page.mouse.move(2, 2)
                page.wait_for_timeout(260)
                page.screenshot(path=target / (name + ".png"), full_page=full)

        expect(f("#run")).to_be_enabled()
        snap("station")
        click("nav a[href='#copilot']")
        click("#roles button:nth-child(2)")
        f("#prompt").fill("帮我优化全场巡检，四个点都扫描，最后回基站。")
        click("#send")
        expect(f("#review .good")).to_have_count(4)
        expect(f("#messages")).to_contain_text("比较了 24 种顺序")
        snap("copilot")
        click("#messages .tools button:first-child")
        click("#confirmYes")
        expect(f("#stepList li")).to_have_count(9)
        expect(f("#estimate")).to_contain_text("预计用时")
        snap("tasks", True)
        click("#run")
        click("#confirmYes")
        expect(f("#phase")).to_have_text("执行中")
        started = time.monotonic()
        expect(f("#stepCount")).to_contain_text("1 / 9", timeout=31000)
        click("nav a[href='#drive']")
        page.wait_for_timeout(3300)
        snap("live")
        click("[data-map=front]")
        snap("front")
        click("[data-map=route]")
        click("nav a[href='#tasks']")
        expect(f("#currentStep")).to_contain_text("第 3 步")
        snap("progress", True)
        click("nav a[href='#sensors']")
        click("#analyze")
        expect(f("#prediction")).to_contain_text("得分")
        snap("laser", True)
        click("[data-sample=dropout]")
        expect(f("#prediction")).to_contain_text("缺测")
        snap("diagnosis", True)
        click("#liveScan")
        click("nav a[href='#drive']")
        expect(f("#stepCount")).to_contain_text("5 / 9", timeout=39000)
        click("[data-map=grid]")
        page.wait_for_timeout(450)
        snap("mapping")
        click("[data-map=route]")
        expect(f("#phase")).to_have_text("已完成", timeout=46000)
        print("Completed in", round(time.monotonic() - started, 2), "wall seconds")
        click("nav a[href='#sensors']")
        expect(f("#view-sensors")).to_be_visible()
        with page.expect_download() as d:
            click("#saveGrid")
        d.value.save_as(target / "Map.zip")
        with zipfile.ZipFile(target / "Map.zip") as z:
            assert z.testzip() is None
            magic, size, depth, pixels = z.read("pilens.pgm").split(b"\n", 3)
            assert (magic, size, depth) == (b"P5", b"142 92", b"255")
            assert len(pixels) == 142 * 92 and set(pixels) == {0, 205, 254}
            coverage = round((1 - pixels.count(205) / len(pixels)) * 100, 1)
            expect(f("#coverage")).to_have_text(f"已知 {coverage}%")
            print("Verified exported coverage", coverage)
        click("nav a[href='#runs']")
        expect(f("#runScans button")).to_have_count(4)
        snap("record", True)
        with page.expect_download() as d:
            click("#exportRun")
        d.value.save_as(target / "record.json")
        with page.expect_download() as d:
            click("#saveTrace")
        d.value.save_as(target / "trace.csv")
        run = json.loads((target / "record.json").read_text(encoding="utf-8"))
        assert run["done"] == 9 and run["status"] == "completed" and len(run["scans"]) == 4
        assert len(run["trace"]) == len((target / "trace.csv").read_text().splitlines()) - 1
        print({k: run[k] for k in ["distance", "done", "elapsed"]}, len(run["trace"]), "samples")
        click("nav a[href='#extensions']")
        snap("extensions", True)
        click("nav a[href='#drive']")
        stop(proc)
        expect(f("#online")).to_have_text("车端离线")
        stack.enter_context(start("host", host_port, options, args.app))
        expect(f("#online")).to_have_text("车端在线")
        expect(f("#mapMode")).to_contain_text("待命")
        click("nav a[href='#runs']")
        click("#refresh")
        expect(f("#runScans button")).to_have_count(4)
        f("#recordFile").set_input_files(str(target / "record.json"))
        expect(f("#runStatus")).to_contain_text("文件")
        expect(f("#runScans button")).to_have_count(4)
        assert not errors, errors
        assert not external, external
        print("PASS: two-process patrol, signal analysis, recording, map, restart and local replay")


if __name__ == "__main__":
    main()
