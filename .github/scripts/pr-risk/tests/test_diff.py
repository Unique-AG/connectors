from pr_risk.diff import parse_diff

DIFF = """diff --git a/a.py b/a.py
index 111..222 100644
--- a/a.py
+++ b/a.py
@@ -1,2 +1,3 @@
 keep
-old
+new
+++not a header
@@ -10,0 +12,1 @@
+tail
diff --git a/new.txt b/new.txt
new file mode 100644
--- /dev/null
+++ b/new.txt
@@ -0,0 +1,2 @@
+one
+two
diff --git a/gone.txt b/gone.txt
deleted file mode 100644
--- a/gone.txt
+++ /dev/null
@@ -1,1 +0,0 @@
-bye
diff --git a/img.png b/img.png
Binary files a/img.png and b/img.png differ
"""


def test_added_line_numbers_follow_the_new_file() -> None:
    first = parse_diff(DIFF)[0]
    assert first.path == "a.py"
    assert first.added_lines == frozenset({2, 3, 12})
    assert (first.added, first.deleted) == (3, 1)


def test_status_comes_from_the_mode_lines() -> None:
    statuses = {file.path: file.status for file in parse_diff(DIFF)}
    assert statuses == {"a.py": "M", "new.txt": "A", "gone.txt": "D", "img.png": "M"}


def test_a_binary_file_has_no_lines() -> None:
    binary = parse_diff(DIFF)[-1]
    assert (binary.added, binary.deleted, binary.added_lines) == (0, 0, frozenset())
