"""The Stack Overflow collectors behind the published corpus."""
import collections
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

POSTS = """<?xml version="1.0" encoding="utf-8"?>
<posts>
<row Id="1" PostTypeId="1" Title="undefined reference when linking" Body="&lt;p&gt;gcc main.o&lt;/p&gt;&lt;pre&gt;&lt;code&gt;undefined reference to `foo'&lt;/code&gt;&lt;/pre&gt;" Tags="&lt;c&gt;&lt;gcc&gt;" Score="3" AnswerCount="3" AcceptedAnswerId="11" CreationDate="2020-01-01T00:00:00.000" />
<row Id="11" PostTypeId="2" ParentId="1" Body="&lt;p&gt;Link with &lt;code&gt;-lfoo&lt;/code&gt; after the objects.&lt;/p&gt;" Score="5" />
<row Id="12" PostTypeId="2" ParentId="1" Body="&lt;p&gt;Or rebuild the library.&lt;/p&gt;" Score="2" />
<row Id="13" PostTypeId="2" ParentId="1" Body="&lt;p&gt;Not upvoted.&lt;/p&gt;" Score="0" />
<row Id="2" PostTypeId="1" Title="How do I centre a div" Body="&lt;p&gt;css&lt;/p&gt;" Tags="&lt;css&gt;" Score="9" AnswerCount="1" AcceptedAnswerId="21" />
<row Id="21" PostTypeId="2" ParentId="2" Body="&lt;p&gt;flexbox&lt;/p&gt;" Score="10" />
</posts>
"""


def test_dump_errors_keeps_accepted_and_upvoted_answers(tmp_path):
    xml, out = tmp_path / "Posts.xml", tmp_path / "rows.jsonl"
    xml.write_text(POSTS, encoding="utf-8")
    subprocess.run([sys.executable, os.path.join(ROOT, "corpus/collect/stackoverflow_dump_errors.py"),
                    "--xml", str(xml), "--out", str(out)], check=True, capture_output=True)
    with open(out, encoding="utf-8") as f:
        rows = [json.loads(line) for line in f]
    assert [(r["id"], r["accepted_answer"], r["answer_score"]) for r in rows] == [
        ("stackoverflow_1_11", True, 5), ("stackoverflow_1_12", False, 2)]
    assert all(r["url"] == "https://stackoverflow.com/questions/1" and r["source"] == "stackoverflow" for r in rows)
    assert rows[0]["answer"] == "Link with `-lfoo` after the objects."


def test_stack_overflow_records_by_collector():
    """corpus/README.md: the URL form tells which collector a Stack Overflow record came from."""
    by, not_accepted = collections.Counter(), collections.Counter()
    with open(os.path.join(ROOT, "data/corpus/records.jsonl"), encoding="utf-8") as f:
        for line in f:
            evidence = json.loads(line)["evidence"]
            if evidence["source"] != "stackoverflow":
                continue
            path = evidence["url"].split("stackoverflow.com", 1)[1]
            name = "dump" if path.startswith("/q/") else "api" if path.count("/") == 3 else "dump_errors"
            by[name] += 1
            not_accepted[name] += not evidence["accepted"]
    assert by == {"dump": 782, "api": 420, "dump_errors": 166}
    assert +not_accepted == {"dump_errors": 71}
