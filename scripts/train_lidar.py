"""Rebuild and evaluate a small diagnostic model on controlled simulated faults only."""

import argparse
import json
import math
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from robot.navigation import HEIGHT, MAX_RANGE, WIDTH, Pose, Site
from robot.signal_quality import (
    CLASSES,
    FEATURES,
    features,
    onnx_bytes,
    predict,
    weights,
)

SEED = 92117


def altered(raw, label, rng, mild=False):
    values = list(raw)
    n = len(values)
    start = rng.randrange(n)
    if label == "dropout":
        for i in range(rng.randint(2, 9) if mild else rng.randint(10, 50)):
            values[(start + i) % n] = None
    elif label == "spikes":
        for i in rng.sample(range(n), rng.randint(1, 5) if mild else rng.randint(6, 28)):
            values[i] = round(rng.uniform(0.2, MAX_RANGE), 4)
    elif label == "stuck":
        frozen = round(rng.uniform(0.4, MAX_RANGE - 0.15), 4)
        for i in range(rng.randint(3, 8) if mild else rng.randint(9, 42)):
            values[(start + i) % n] = frozen
    return values


def samples(site, poses, seed, mild=False):
    rng = random.Random(seed)
    for _ in range(poses):
        while True:
            pose = Pose(
                rng.uniform(0, WIDTH), rng.uniform(0, HEIGHT), rng.uniform(-math.pi, math.pi)
            )
            if site.free(pose.xy):
                break
        raw = site.scan(pose)
        # All four variants share the pose and background. Split by site before expanding.
        sigma = rng.uniform(0, 0.035)
        if rng.random() < 0.85:
            raw = [
                min(MAX_RANGE, round(x + rng.gauss(0, sigma), 4)) if x < MAX_RANGE else x
                for x in raw
            ]
            for i in rng.sample(range(len(raw)), rng.randrange(4)):
                raw[i] = None
            if rng.random() < 0.35:
                raw[rng.randrange(len(raw))] = round(rng.uniform(0.2, MAX_RANGE), 4)
        for idx, label in enumerate(CLASSES):
            yield features(altered(raw, label, rng, mild)), idx


def train(include_mild):
    import numpy as np
    from sklearn.neural_network import MLPClassifier
    from sklearn.preprocessing import StandardScaler
    from threadpoolctl import threadpool_limits

    data = [
        row
        for i, name in enumerate(("warehouse", "yard"))
        for mild in ([False, True] if include_mild else [False])
        for row in samples(Site(layout=name), 600, SEED + i + 10 * int(mild), mild)
    ]
    vectors, labels = zip(*data, strict=True)
    scaler = StandardScaler()
    x = scaler.fit_transform(np.asarray(vectors))
    model = MLPClassifier(hidden_layer_sizes=(16,), random_state=SEED, max_iter=400, alpha=0.02)
    with threadpool_limits(limits=1):
        model.fit(x, labels)
    result = dict(
        classes=CLASSES,
        features=FEATURES,
        mean=scaler.mean_.tolist(),
        scale=scaler.scale_.tolist(),
        layers=[
            dict(w=w.T.tolist(), b=b.tolist())
            for w, b in zip(model.coefs_, model.intercepts_, strict=True)
        ],
    )
    print("Training frames", len(data), "iterations", model.n_iter_)
    np.testing.assert_allclose(
        [predict(result, v) for v in vectors], model.predict_proba(x), atol=1e-9
    )
    return result


def evaluate(model, mild=False, graph=None):
    data = list(samples(Site(layout="slalom"), 300, SEED + 20 + int(mild), mild))
    matrix = [[0] * len(CLASSES) for _ in CLASSES]
    scores = []
    for vector, truth in data:
        score = predict(model, vector)
        scores.append(score)
        matrix[truth][score.index(max(score))] += 1
    correct = sum(row[i] for i, row in enumerate(matrix))
    report = dict(frames=len(data), correct=correct, confusion=matrix)
    if graph:
        import numpy as np
        import onnxruntime as ort

        session = ort.InferenceSession(graph, providers=["CPUExecutionProvider"])
        out = session.run(None, {"features": np.asarray([row[0] for row in data], np.float32)})[0]
        error = float(np.max(np.abs(out - scores)))
        np.testing.assert_allclose(out, scores, atol=0.00001, rtol=0)
        np.testing.assert_array_equal(out.argmax(axis=1), np.argmax(scores, axis=1))
        report["onnx_max_absolute_error"] = error
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--train", type=Path, help="Train and save JSON weights. Default evaluates bundled weights."
    )
    parser.add_argument("--onnx", type=Path, help="Also export ONNX and verify numerical parity.")
    parser.add_argument("--report", type=Path, help="Save evaluation to a JSON file.")
    args = parser.parse_args()
    model = train(True) if args.train else weights()
    graph = onnx_bytes(model) if args.onnx else None
    report = dict(
        classes=CLASSES,
        training_sites=["warehouse", "yard"],
        evaluation_site="slalom",
        seed=SEED,
        nominal=evaluate(model, graph=graph),
        mild=evaluate(model, True, graph),
    )
    if args.train:
        baseline = train(False)
        report["baseline_model"] = dict(nominal=evaluate(baseline), mild=evaluate(baseline, True))
    print(json.dumps(report, indent=2))
    for path, data in [(args.train, model), (args.report, report)]:
        if path:
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    if args.onnx:
        args.onnx.parent.mkdir(exist_ok=True, parents=True)
        args.onnx.write_bytes(graph)


if __name__ == "__main__":
    main()
