#!/usr/bin/env python3
"""Prove the real Linear regression rejects the PR's previous identity conversion."""

import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET


SOURCE = Path("src/lightning/fabric/plugins/precision/amp.py")
NODE = "tests/tests_fabric/plugins/precision/test_amp.py::test_amp_converts_numpy_float64_for_linear"
OVERRIDE = """    @override
    def convert_input(self, data: Any) -> Any:
        return apply_to_collection(data, function=_convert_fp_tensor, dtype=Tensor, dst_type=torch.get_default_dtype())

"""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--preflight", action="store_true")
    args = parser.parse_args()
    original = SOURCE.read_bytes()
    text = original.decode()
    assert text.count(OVERRIDE) == 1, "expected exactly one reviewed input conversion override"
    mutated = text.replace(OVERRIDE, "", 1)
    compile(mutated, str(SOURCE), "exec")
    if args.preflight:
        print("Identity-conversion control anchor and Python syntax verified; no test executed.")
        return

    directory = Path(os.environ["RUNNER_TEMP"]) / "amp-float64-control"
    directory.mkdir(parents=True, exist_ok=True)
    report = directory / "identity.xml"
    log = directory / "identity.log"
    command = [sys.executable, "-m", "pytest", "-q", "--color=no", "--timeout=60", NODE]
    try:
        SOURCE.write_text(mutated)
        result = subprocess.run(
            [*command, f"--junitxml={report}"], text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180
        )
        log.write_text(result.stdout)
        print(result.stdout, end="", flush=True)
        assert result.returncode == 1, f"expected one runtime test failure, got exit {result.returncode}"
        root = ET.parse(report).getroot()
        cases = list(root.iter("testcase"))
        assert len(cases) == 1, f"expected one executed test, got {len(cases)}"
        assert cases[0].attrib["name"] == "test_amp_converts_numpy_float64_for_linear"
        failure = cases[0].find("failure")
        assert failure is not None and cases[0].find("error") is None
        assert not list(root.iter("error")), "collection/setup errors cannot satisfy the control"
        message = failure.attrib.get("message", "") + (failure.text or "")
        assert "RuntimeError" in message and "mat1 and mat2" in message, message
        assert "Double" in message and "BFloat16" in message, message
        print("CONTROL PASS: previous identity input conversion caused the intended Double/BFloat16 Linear failure.")
    finally:
        SOURCE.write_bytes(original)
        assert hashlib.sha256(SOURCE.read_bytes()).digest() == hashlib.sha256(original).digest()
        subprocess.run(["git", "diff", "--exit-code", "--", str(SOURCE)], check=True)

    subprocess.run(command, check=True, timeout=180)
    print("RESTORED PASS: the exact source regression passed after restoring the original file bytes.")


if __name__ == "__main__":
    main()
