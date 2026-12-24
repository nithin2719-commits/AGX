"""The Command Center's Development workspace reads git from the folder it is
pointed at: a plain clone, a worktree (.git is a file) and a folder that is not
a repository at all."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import workspaces_os


def git(cwd, *args):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_CONFIG_NOSYSTEM="1")
    subprocess.run(["git", "-C", cwd, *args], check=True, capture_output=True, env=env)


@unittest.skipUnless(shutil.which("git"), "needs git")
class DevWorkspaceGit(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(self.repo)
        git(self.repo, "init", "-q", "-b", "main")
        with open(os.path.join(self.repo, "a.py"), "w") as f:
            f.write("x = 1\n")
        git(self.repo, "add", "a.py")
        git(self.repo, "commit", "-q", "-m", "first")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_plain_clone(self):
        g = workspaces_os.dev_overview(path=self.repo)["git"]
        self.assertTrue(g["is_git"])
        self.assertEqual(g["branch"], "main")
        self.assertEqual(len(g["recent_commits"]), 1)

    def test_worktree_where_dot_git_is_a_file(self):
        wt = os.path.join(self.tmp, "wt")
        git(self.repo, "worktree", "add", "-q", "-b", "feature", wt)
        self.assertTrue(os.path.isfile(os.path.join(wt, ".git")))
        with open(os.path.join(wt, "b.py"), "w") as f:
            f.write("y = 2\n")
        g = workspaces_os.dev_overview(path=wt)["git"]
        self.assertTrue(g["is_git"], "a worktree is a git checkout")
        self.assertEqual(g["branch"], "feature")
        self.assertEqual(g["dirty_files"], ["?? b.py"])

    def test_not_a_repository(self):
        plain = os.path.join(self.tmp, "plain")
        os.makedirs(plain)
        self.assertFalse(workspaces_os.dev_overview(path=plain)["git"]["is_git"])


if __name__ == "__main__":
    unittest.main()
