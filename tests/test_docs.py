"""문서: 영어가 기본이고 한국어가 짝이다(README는 일본어·중국어도). 링크가 가리키는 파일과 제목이 있는지 본다."""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "win"))
import make_release  # noqa: E402

READMES = ["README.md", "README.ko.md", "README.ja.md", "README.zh-CN.md"]
GUIDES = ["app", "install", "install-windows", "local-llm", "minutes", "record", "speakers", "transcribe"]
PAGES = READMES + [f"docs/{name}{end}.md" for name in GUIDES for end in ("", ".ko")]


def body(text):
    """코드 울타리를 뺀 글"""
    return re.sub(r"^\s*```.*?^\s*```", "", text, flags=re.S | re.M)


def anchors(text):
    """GitHub가 제목에 붙이는 이름들"""
    return {re.sub(r"[^\w\- ]", "", title.strip().lower()).replace(" ", "-") for title in re.findall(r"^#+ (.+)$", body(text), re.M)}


class DocsTest(unittest.TestCase):
    def read(self, name):
        return (ROOT / name).read_text(encoding="utf-8")

    def test_every_page_points_to_its_other_languages(self):
        for name in READMES:
            for other in READMES:
                if other != name:
                    self.assertIn(f"]({other})", self.read(name).split("##")[0], name)
        for name in GUIDES:
            self.assertIn(f"]({name}.ko.md)", self.read(f"docs/{name}.md").split("\n## ")[0])
            self.assertIn(f"]({name}.md)", self.read(f"docs/{name}.ko.md").split("\n## ")[0])

    def test_links_lead_somewhere(self):
        for name in PAGES:
            here = ROOT / name
            for link in re.findall(r"\]\(([^)\s]+)\)", body(self.read(name))):
                if "://" in link:
                    continue
                path, _, anchor = link.partition("#")
                target = (here.parent / path).resolve() if path else here
                self.assertTrue(target.is_file(), f"{name}: {link}")
                if anchor:
                    self.assertIn(anchor, anchors(target.read_text(encoding="utf-8")), f"{name}: {link}")

    def test_the_guides_are_the_pairs_in_the_docs_folder(self):
        """묶음에는 영어와 한국어가 짝인 것만 들어간다(tools/win/make_release.py): 짝을 빠뜨린 글은 받는 사람에게 가지 않는다"""
        have = [p.relative_to(ROOT).as_posix() for p in [*ROOT.glob("*.md"), *(ROOT / "docs").rglob("*.md")]]
        self.assertEqual(sorted(make_release.for_readers(have)), sorted([*PAGES, "THIRD-PARTY-NOTICES.md"]))

    def test_they_only_link_to_what_goes_with_them(self):
        for name in [*PAGES, "THIRD-PARTY-NOTICES.md", "examples/data/README.md"]:
            for link in re.findall(r"\]\(([^)\s]+)\)", body(self.read(name))):
                if "://" in link or link.startswith("#"):
                    continue
                target = (ROOT / name).parent.joinpath(link.partition("#")[0]).resolve().relative_to(ROOT).as_posix()
                self.assertEqual(make_release.for_readers([*PAGES, "THIRD-PARTY-NOTICES.md", target])[-1], target, f"{name}: {link}")

    def test_the_english_pages_are_in_english(self):
        """한글은 파일 이름, 실제로 한국어로 나오는 단추와 글(「」나 `` 안), 언어 이름에만"""
        for name in ["README.md"] + [f"docs/{n}.md" for n in GUIDES]:
            text = re.sub(r"「[^」]*」|`[^`\n]*`|\[한국어\]", "", body(self.read(name)))
            self.assertEqual(re.findall(r"[가-힣]+", text), [], name)


class CommandTest(unittest.TestCase):
    def test_windows_commands_work_in_powershell(self):
        """문서가 쓰라는 셸은 PowerShell이다: %이름%을 풀지 않고, 따옴표로 묶은 경로는 &가 있어야 실행된다"""
        for path in [*ROOT.glob("README*.md"), *(ROOT / "docs").glob("install-windows*.md")]:
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                self.assertNotRegex(line, r"%\w+%\S*\.cmd", f"{path.name}:{n}")


if __name__ == "__main__":
    unittest.main()
