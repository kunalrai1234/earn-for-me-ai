from pathlib import Path
import pandas as pd
from skill import run


def test_python_csv_automation_skill(tmp_path: Path) -> None:
    sample = Path(__file__).parent / "practice_inputs" / "task_1.json"
    res = run({"input_file": str(sample)}, tmp_path)
    out = Path(res["output_file"])
    assert out.exists()
    assert res["rows_processed"] == 2
    df = pd.read_excel(out)
    assert len(df) == 2
