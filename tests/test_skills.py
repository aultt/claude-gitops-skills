"""Every skill loads, every link inside the repo resolves, and every placeholder is defined."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS = sorted((ROOT / '.claude/skills').glob('*/SKILL.md'))
DOCS = [p for p in sorted(ROOT.rglob('*.md')) if '.git' not in p.relative_to(ROOT).parts]
FENCE = re.compile(r'^ *```.*?^ *```', re.M | re.S)
LINK = re.compile(r'\[[^\]]*\]\(([^)\s]+)\)')


def anchors(path):
    """GitHub's anchors for the headings of a file."""
    headings = re.findall(r'^#+ (.+)$', FENCE.sub('', path.read_text()), re.M)
    return {re.sub(r'[^\w\- ]', '', h.lower()).replace(' ', '-') for h in headings}


class Skills(unittest.TestCase):
    def test_there_are_eleven(self):
        self.assertEqual(len(SKILLS), 11)

    def test_frontmatter(self):
        for path in SKILLS:
            with self.subTest(skill=path.parent.name):
                match = re.match(r'---\nname: (.+)\ndescription: "([^"\n]+)"\n---\n', path.read_text())
                self.assertIsNotNone(match)
                self.assertEqual(match.group(1), path.parent.name)
                self.assertLessEqual(len(match.group(2)), 1024)

    def test_each_skill_states_its_boundaries(self):
        for path in SKILLS:
            with self.subTest(skill=path.parent.name):
                self.assertTrue('\n## Boundaries\n' in path.read_text())

    def test_skills_named_in_a_skill_exist(self):
        names = {p.parent.name for p in SKILLS}
        for path in SKILLS:
            for name in re.findall(r'`/([a-z][a-z-]+)`', path.read_text()):
                with self.subTest(skill=path.parent.name, name=name):
                    self.assertIn(name, names)

    def test_shared_placeholders_are_defined(self):
        defined = (ROOT / 'examples/CLAUDE.md').read_text()
        shared = re.compile(r'<(?:git-url|owner|repo|operator|handoff-dir|bot[a-z-]*)>')
        for path in SKILLS:
            for name in set(shared.findall(path.read_text())):
                with self.subTest(skill=path.parent.name, name=name):
                    self.assertIn(name, defined)


class Links(unittest.TestCase):
    def test_links_resolve(self):
        for path in DOCS:
            for target in LINK.findall(FENCE.sub('', path.read_text())):
                if target.startswith('https://'):
                    continue
                with self.subTest(file=str(path.relative_to(ROOT)), target=target):
                    name, _, anchor = target.partition('#')
                    file = (path.parent / name).resolve() if name else path
                    self.assertTrue(file.exists())
                    if anchor:
                        self.assertIn(anchor, anchors(file))


if __name__ == '__main__':
    unittest.main()
