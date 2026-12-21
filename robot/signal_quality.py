"""Read-only single-frame diagnostics for simulated 180-ray LiDAR.

No navigation, control, I/O paths from the client or executable model serialization.
The exact same dense network can run in plain Python or on ONNX Runtime.
"""

import json
import math
from importlib.resources import files

from .navigation import BEAMS, MAX_RANGE, decode_scan

CLASSES = ("baseline", "dropout", "spikes", "stuck")
LABELS = ("接近基准样本", "疑似连续缺测", "疑似零散跳点", "疑似固定读数段")
FEATURES = (
    "missing",
    "longest_gap",
    "repeated",
    "longest_run",
    "small_delta",
    "large_delta",
    "very_large_delta",
    "isolated_spikes",
    "roughness",
    "high_quantile",
)


def longest(flags):
    # A single missing sector may straddle the scanner's zero bearing.
    best = run = 0
    for hit in flags * 2:
        run = run + 1 if hit else 0
        best = max(run, best)
    return min(best, len(flags))


def features(ranges):
    """Rotation-invariant features. Range limits do not count as frozen returns."""
    n = len(ranges)
    missing = [v is None for v in ranges]
    repeated, gaps = [], []
    jumps = 0
    roughness = 0.0
    for i, b in enumerate(ranges):
        a, c = ranges[i - 1], ranges[(i + 1) % n]
        valid = a is not None and b is not None
        repeated.append(valid and a == b and b < MAX_RANGE)
        if valid:
            gaps.append(abs(b - a))
            if c is not None:
                jumps += (b - a) * (b - c) > 0 and min(abs(a - b), abs(c - b)) > 0.45
                roughness += min(abs(a + c - 2 * b), 3)
    gaps.sort()
    return [
        sum(missing) / n,
        longest(missing) / n,
        sum(repeated) / n,
        longest(repeated) / n,
        sum(d < 0.04 for d in gaps) / n,
        sum(d > 0.60 for d in gaps) / n,
        sum(d > 1.60 for d in gaps) / n,
        jumps / n,
        roughness / n,
        gaps[int(len(gaps) * 0.90)] if gaps else 0,
    ]


def weights():
    path = files("robot").joinpath("data").joinpath("laser_mlp.json")
    model = json.loads(path.read_text(encoding="utf-8"))
    if model["features"] != list(FEATURES) or model["classes"] != list(CLASSES):
        raise ValueError("激光诊断模型版本不兼容")
    return model


def predict(model, vector):
    x = [(v - a) / b for v, a, b in zip(vector, model["mean"], model["scale"], strict=True)]
    for index, layer in enumerate(model["layers"]):
        x = [
            b + sum(v * w for v, w in zip(x, row, strict=True))
            for b, row in zip(layer["b"], layer["w"], strict=True)
        ]
        if index == 0:
            x = [max(v, 0) for v in x]
    y = [math.exp(v - max(x)) for v in x]
    total = sum(y)
    return [v / total for v in y]


def onnx_bytes(model):
    """Build from packaged numbers only, with no model paths from the network."""
    import numpy as np
    from onnx import TensorProto, checker, helper, numpy_helper

    const, nodes = [], []
    for name in ("mean", "scale"):
        const.append(numpy_helper.from_array(np.asarray(model[name], np.float32), name))
    nodes.append(helper.make_node("Sub", ["features", "mean"], ["centered"]))
    nodes.append(helper.make_node("Div", ["centered", "scale"], ["normalized"]))
    for index, layer in enumerate(model["layers"]):
        w, b = "W" + str(index), "B" + str(index)
        const.append(numpy_helper.from_array(np.asarray(layer["w"], np.float32).T, w))
        const.append(numpy_helper.from_array(np.asarray(layer["b"], np.float32), b))
        source = "hidden" if index else "normalized"
        dest = "logits" if index else "dense"
        nodes.append(helper.make_node("Gemm", [source, w, b], [dest]))
        if index == 0:
            nodes.append(helper.make_node("Relu", [dest], ["hidden"]))
    nodes.append(helper.make_node("Softmax", ["logits"], ["scores"], axis=1))
    graph = helper.make_graph(
        nodes,
        "pilens_laser_quality",
        [helper.make_tensor_value_info("features", TensorProto.FLOAT, [None, len(FEATURES)])],
        [helper.make_tensor_value_info("scores", TensorProto.FLOAT, [None, len(CLASSES)])],
        initializer=const,
    )
    output = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)], ir_version=9)
    checker.check_model(output)
    return output.SerializeToString()


class Analyzer:
    def __init__(self, engine="python"):
        self.model = weights()
        self.engine = engine
        self.session = None
        if engine == "onnx":
            import onnxruntime as ort

            settings = ort.SessionOptions()
            settings.intra_op_num_threads = 1
            self.session = ort.InferenceSession(
                onnx_bytes(self.model), settings, providers=["CPUExecutionProvider"]
            )
        elif engine != "python":
            raise ValueError("未知激光诊断后端")

    def scores(self, vector):
        if self.session is None:
            return predict(self.model, vector)
        import numpy as np

        return self.session.run(["scores"], {"features": np.asarray([vector], np.float32)})[0][
            0
        ].tolist()

    def analyze(self, raw):
        scan = decode_scan(raw)
        values = scan["ranges"]
        if (
            len(values) != BEAMS
            or abs(abs(scan["angle_increment"]) * BEAMS - math.tau) > 0.005
            or scan["range_max"] != MAX_RANGE
        ):
            raise ValueError("诊断模型仅适用 180 线、360°、8 米量程的仿真扫描")
        vector = features(values)
        result = self.scores(vector)
        winner = max(range(len(result)), key=result.__getitem__)
        return dict(
            code=CLASSES[winner],
            label=LABELS[winner],
            score=round(result[winner], 4),
            engine=self.engine,
            missing=values.count(None),
            gap=round(BEAMS * vector[1]),
            repeated=round(BEAMS * vector[3]),
            spikes=round(BEAMS * vector[7]),
        )
