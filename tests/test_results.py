"""The published ledgers must reproduce the numbers reported in the thesis."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from analysis import make_tables as T  # noqa: E402
from analysis.check_ledger import check  # noqa: E402

B = T.Bench()


def column(table, key_col=0):
    head, body = table
    return {row[key_col]: row for row in body}


def test_ledger_is_complete():
    assert check() == []
    assert len(B.scores) == 11_700


def test_summarize_matches_the_tables():
    from analysis.summarize import summarize
    cells = summarize()
    assert len(cells) == 234
    assert cells[("laptop", "exclude", "ministral-3:8b-instruct-2512-q4_K_M", "hybrid")] == (50, 52.0, 22.0)
    assert cells[("workstation", "include", "ministral-3:8b-instruct-2512-q4_K_M", "hybrid")] == (50, 96.0, 80.0)


def test_question_strata():
    rows = column(T.t_strata(B))
    assert rows["Code change"][-1] == 18
    assert rows["Build configuration change"][-1] == 16
    assert rows["Environment change"][-1] == 16
    assert rows["Total"][1:] == [13, 12, 12, 13, 50]


def test_accuracy_source_included():      # thesis table 9: laptop SR, SA, workstation SR, SA
    rows = column(T.t_accuracy(B, "include"))
    assert rows["Dense"][1:] == ["89.2", "76.2", "90.8", "77.1"]
    assert rows["Hybrid"][1:] == ["89.2", "77.2", "90.2", "76.8"]
    assert rows["Graph"][1:] == ["81.4", "68.5", "82.2", "68.5"]
    assert rows["Vector+Graph"][1:] == ["31.1", "18.8", "32.3", "18.9"]


def test_accuracy_source_excluded():      # thesis table 11
    rows = column(T.t_accuracy(B, "exclude"))
    assert rows["No-RAG"][1:] == ["23.4", "7.7", "22.9", "8.0"]
    assert rows["Dense"][1:] == ["30.5", "13.8", "28.9", "12.2"]
    assert rows["Hybrid"][1:] == ["34.0", "14.3", "32.3", "13.2"]
    assert rows["Graph"][1:] == ["25.7", "9.1", "26.8", "8.8"]
    assert rows["Vector+Graph"][1:] == ["30.6", "13.2", "31.8", "13.2"]


def test_source_case_retrieval():         # thesis table 10
    rows = column(T.t_source_retrieval(B))
    assert rows["Dense"][1:] == ["49/50 (98%)", "50/50 (100%)"]
    assert rows["Hybrid"][1:] == ["49/50 (98%)", "49/50 (98%)"]
    assert rows["Graph"][1:] == ["44/50 (88%)", "44/50 (88%)"]
    assert rows["Vector+Graph"][1:] == ["10/50 (20%)", "13/50 (26%)"]


def test_external_questions():            # thesis table 13
    rows = column(T.t_external(B))
    assert rows["No-RAG"][1:] == ["68.1", "26.6"]
    assert rows["Dense"][1:] == ["69.5", "32.4"]
    assert rows["Hybrid"][1:] == ["69.0", "29.4"]
    assert rows["Graph"][1:] == ["64.6", "27.5"]
    assert rows["Vector+Graph"][1:] == ["64.6", "23.4"]


def test_retrieval_latency():             # thesis table 14: mean / p95 in ms
    rows = column(T.t_retrieval_latency(B))
    assert rows["Dense"][1:] == ["19.77 / 27.88", "23.07 / 49.11", "12.92 / 17.11", "14.39 / 24.91"]
    assert rows["Hybrid"][1:] == ["55.13 / 78.30", "54.63 / 79.00", "47.46 / 62.14", "47.62 / 63.36"]
    assert rows["Graph"][1:] == ["1.64 / 6.30", "1.65 / 5.91", "1.30 / 3.79", "1.33 / 3.58"]
    assert rows["Vector+Graph"][1:] == ["24.31 / 33.37", "25.06 / 35.09", "17.73 / 21.67", "17.66 / 22.32"]


def test_response_time_by_config():       # thesis table 15, seconds
    rows = column(T.t_response_time(B))
    assert rows["Dense"][1:] == ["58.70", "66.01", "1.77", "2.07"]
    assert rows["Hybrid"][1:] == ["58.48", "66.51", "1.81", "2.10"]
    assert rows["Graph"][1:] == ["58.73", "67.19", "1.82", "2.11"]
    assert rows["Vector+Graph"][1:] == ["64.23", "67.16", "2.04", "2.10"]


def test_model_ranks():                   # thesis tables 16, 17 and 20, first and last rows
    sr = T.t_model_rank(B, B.sr, "SR")[1]
    assert sr[0] == [1, "Ministral 3 8B", "45.0 / 78.0", 1, "Ministral 3 8B", "44.0 / 80.0"]
    assert sr[-1] == [13, "Granite 4.2 8B", "11.5 / 72.5", 13, "Granite 4.2 8B", "14.0 / 72.5"]
    sa = T.t_model_rank(B, B.sa, "SA")[1]
    assert sa[0][:3] == [1, "Ministral 3 8B", "17.0 / 62.5"] and sa[1][:3] == [1, "Qwen3 8B", "17.0 / 67.5"]
    assert sa[0][3:] == [1, "Ministral 3 8B", "20.0 / 64.0"]
    time = T.t_model_time(B)[1]
    assert time[0] == [1, "Granite 4.0 Micro-H 3B", "23.62 / 24.24", 1, "Qwen2.5-Coder 3B", "0.58 / 0.56"]
    assert time[-1] == [13, "Granite 4.2 8B", "167.42 / 158.36", 13, "Granite 4.2 8B", "5.70 / 5.67"]


def test_top3_counts():                   # thesis table 21
    rows = column(T.t_top3(B))
    assert rows["Qwen3 8B"][1:] == [5, 0, 5, 4, 0, 4]
    assert rows["Ministral 3 8B"][1:] == [4, 0, 4, 4, 0, 4]
    assert rows["Qwen2.5-Coder 7B"][1:] == [2, 0, 2, 3, 0, 3]
    assert len(rows) == 8


def test_selected_configurations():       # thesis section 3.3
    rows = {(r[0], r[1]): r for r in T.t_selected(B)[1]}
    assert rows[("Laptop (CPU)", "Qwen3 8B")][3:] == ["44 / 18", "94 / 84", "67.97 / 64.35"]
    assert rows[("Laptop (CPU)", "Ministral 3 8B")][3:5] == ["52 / 22", "92 / 78"]
    assert rows[("Workstation (GPU)", "Ministral 3 8B")][3:] == ["50 / 18", "96 / 80", "4.04 / 3.25"]


def test_committed_tables_are_current(tmp_path, monkeypatch):
    """results/tables/ is what `make tables` writes from the ledgers."""
    committed = T.OUT
    monkeypatch.setattr(T, "OUT", str(tmp_path))
    T.main()
    names = sorted(os.listdir(committed))
    assert sorted(os.listdir(tmp_path)) == names
    for name in names:
        with open(os.path.join(committed, name), "rb") as a, open(tmp_path / name, "rb") as b:
            assert a.read() == b.read(), name
