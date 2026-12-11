"""Testes do gabarito derivado do diff da correção."""

from incident_copilot.lca.truth import DerivedFile, derive_files, fix_kind, is_test_file

MODIFIED = """\
diff --git a/src/a.py b/src/a.py
index 111..222 100644
--- a/src/a.py
+++ b/src/a.py
@@ -10,3 +10,3 @@ def f():
 keep
-old
+new
 tail
"""


def test_modified_line_uses_old_side() -> None:
    assert derive_files(MODIFIED) == [DerivedFile("src/a.py", (11, 11))]


def test_pure_insertion_points_to_previous_line() -> None:
    diff = """\
diff --git a/a.py b/a.py
--- a/a.py
+++ b/a.py
@@ -5,2 +5,3 @@
 one
+added
 two
"""
    assert derive_files(diff) == [DerivedFile("a.py", (5, 5))]


def test_insertion_at_top_has_minimum_line_one() -> None:
    diff = """\
diff --git a/a.py b/a.py
--- a/a.py
+++ b/a.py
@@ -1,1 +1,2 @@
+first
 one
"""
    assert derive_files(diff) == [DerivedFile("a.py", (1, 1))]


def test_two_hunks_two_ranges() -> None:
    diff = """\
diff --git a/a.py b/a.py
--- a/a.py
+++ b/a.py
@@ -1,3 +1,2 @@
 a
-b
-c
+x
@@ -20,2 +20,2 @@
-z
+y
 end
"""
    assert derive_files(diff) == [
        DerivedFile("a.py", (2, 3)),
        DerivedFile("a.py", (20, 20)),
    ]


def test_dashes_inside_hunk_are_content() -> None:
    diff = """\
diff --git a/a.sql b/a.sql
--- a/a.sql
+++ b/a.sql
@@ -3,2 +3,1 @@
--- comment
 keep
"""
    assert derive_files(diff) == [DerivedFile("a.sql", (3, 3))]


def test_new_file_has_no_lines() -> None:
    diff = """\
diff --git a/n.py b/n.py
new file mode 100644
index 000..111
--- /dev/null
+++ b/n.py
@@ -0,0 +1,2 @@
+a
+b
"""
    assert derive_files(diff) == [DerivedFile("n.py", None)]


def test_rename_uses_old_path() -> None:
    diff = """\
diff --git a/old.py b/new.py
similarity index 80%
rename from old.py
rename to new.py
--- a/old.py
+++ b/new.py
@@ -1,2 +1,2 @@
 a
-b
+c
"""
    assert derive_files(diff) == [DerivedFile("old.py", (2, 2))]


def test_pure_rename_without_hunks() -> None:
    diff = """\
diff --git a/old.py b/new.py
similarity index 100%
rename from old.py
rename to new.py
"""
    assert derive_files(diff) == [DerivedFile("old.py", None)]


def test_deleted_file_uses_old_lines() -> None:
    diff = """\
diff --git a/d.py b/d.py
deleted file mode 100644
index 111..000
--- a/d.py
+++ /dev/null
@@ -1,3 +0,0 @@
-a
-b
-c
"""
    assert derive_files(diff) == [DerivedFile("d.py", (1, 3))]


def test_binary_file_has_no_lines() -> None:
    diff = """\
diff --git a/img.png b/img.png
index 111..222 100644
Binary files a/img.png and b/img.png differ
"""
    assert derive_files(diff) == [DerivedFile("img.png", None)]


def test_no_newline_marker_is_ignored() -> None:
    diff = """\
diff --git a/a.txt b/a.txt
--- a/a.txt
+++ b/a.txt
@@ -1,2 +1,2 @@
 a
-b
\\ No newline at end of file
+c
\\ No newline at end of file
"""
    assert derive_files(diff) == [DerivedFile("a.txt", (2, 2))]


def test_multiple_files_in_order() -> None:
    assert [f.path for f in derive_files(MODIFIED + MODIFIED.replace("a.py", "b.py"))] == [
        "src/a.py",
        "src/b.py",
    ]


def test_empty_diff() -> None:
    assert derive_files("") == []


def test_is_test_file() -> None:
    assert is_test_file("tests/unit/x.py")
    assert is_test_file("pkg/test/x.txt")
    assert is_test_file("pkg/test_a.py")
    assert is_test_file("pkg/a_test.py")
    assert is_test_file("conftest.py")
    assert not is_test_file("src/a.py")
    assert not is_test_file("src/testing_utils.py")


def test_fix_kind_code() -> None:
    assert fix_kind(["src/a.py", "tests/test_a.py"]) == "code"


def test_fix_kind_test_only() -> None:
    assert fix_kind(["tests/test_a.py"]) == "test_only"


def test_fix_kind_other() -> None:
    assert fix_kind(["requirements.txt"]) == "other"


def test_form_feed_in_context_line_does_not_shift_lines() -> None:
    diff = "diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -1,3 +1,2 @@\n a\n \x0c\n-old\n"
    assert derive_files(diff) == [DerivedFile("a.py", (3, 3))]


def test_unicode_separator_and_lone_cr_inside_line_do_not_shift_lines() -> None:
    diff = (
        "diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n"
        "@@ -1,3 +1,2 @@\n x\u2028y\n a\rb\n-old\n"
    )
    assert derive_files(diff) == [DerivedFile("a.py", (3, 3))]
