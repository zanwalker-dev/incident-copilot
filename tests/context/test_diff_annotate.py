from incident_copilot.context.diff_annotate import annotate_diff

DIFF = """diff --git a/src/a.py b/src/a.py
index 111..222 100644
--- a/src/a.py
+++ b/src/a.py
@@ -40,4 +40,5 @@ def f():
     ctx1
-    old
+    new1
+    new2
     ctx2
 ctx3
@@ -90,2 +91,2 @@
 keep
-gone
+--- tricky
\\ No newline at end of file
"""


def test_annotate_diff_numbers_new_file_lines() -> None:
    lines = annotate_diff(DIFF).splitlines()
    assert lines[0] == "diff --git a/src/a.py b/src/a.py"
    assert lines[4].startswith("@@ -40,4 +40,5 @@")
    assert lines[5] == "L40 |     ctx1"
    assert lines[6] == "    |-    old"
    assert lines[7] == "L41 |+    new1"
    assert lines[8] == "L42 |+    new2"
    assert lines[9] == "L43 |     ctx2"
    assert lines[10] == "L44 | ctx3"


def test_annotate_diff_resets_per_hunk_and_keeps_markers() -> None:
    lines = annotate_diff(DIFF).splitlines()
    assert lines[11].startswith("@@ -90,2 +91,2 @@")
    assert lines[12] == "L91 | keep"
    assert lines[13] == "    |-gone"
    assert lines[14] == "L92 |+--- tricky"
    assert lines[15] == "\\ No newline at end of file"


def test_annotate_diff_empty() -> None:
    assert annotate_diff("") == ""
