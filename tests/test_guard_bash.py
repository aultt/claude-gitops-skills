"""Tests for the Claude Code Bash guard hook (.claude/hooks/guard_bash.py)."""
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / '.claude/hooks/guard_bash.py'
SPEC = importlib.util.spec_from_file_location('guard_bash', HOOK)
guard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(guard)
EXAMPLE = ROOT / '.claude/guard.example.json'
COMPLETE = {'remote': 'bot', 'protected_branches': ['main'], 'ssh_host': 'git@git-bot',
            'ssh_greeting': 'Hi there, my-bot!'}


def settings(data):
    """Settings read from a real file holding `data`."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'guard.json'
        path.write_text(data if isinstance(data, str) else json.dumps(data))
        return guard.Settings(path)


# The tests never read the guard.json of whoever runs them.
guard.SETTINGS = settings(COMPLETE)


def git(cwd, *args):
    subprocess.run(['git', '-C', cwd, *args], check=True, capture_output=True)


class RepoCase(unittest.TestCase):
    """A throwaway repo on `feature`, with remotes `bot` and `origin`."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = self.tmp.name
        git(self.repo, 'init', '-q', '-b', 'main')
        git(self.repo, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q',
            '--allow-empty', '-m', 'init')
        git(self.repo, 'remote', 'add', 'bot', 'ssh://git@git-bot/my-org/gitops.git')
        git(self.repo, 'remote', 'add', 'origin', 'https://git.example.com/my-org/gitops')
        git(self.repo, 'switch', '-q', '-c', 'feature')
        patcher = mock.patch.object(guard, 'identity_ok', return_value=True)
        self.identity = patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)

    def decision(self, command, cwd=None):
        result = guard.decide(command, cwd or self.repo)
        return result[0] if result else None


class PushTests(RepoCase):
    def test_feature_branch_to_the_bot_remote_is_allowed(self):
        for command in ('git push bot feature', 'git push -u bot feature',
                        'git push bot claude/x', 'git push bot HEAD',
                        'git push --force-with-lease bot feature',
                        'git -c user.name=my-bot push bot feature'):
            with self.subTest(command=command):
                self.assertIsNone(self.decision(command))

    def test_every_spelling_of_main_is_denied(self):
        for command in ('git push bot main', 'git push bot HEAD:main',
                        'git push bot feature:main', 'git push bot +feature:main',
                        'git push bot refs/heads/feature:refs/heads/main',
                        'git push bot :main', 'git push --delete bot main',
                        'git push origin main', 'git push bot --all', 'git push bot --mirror'):
            with self.subTest(command=command):
                self.assertEqual(self.decision(command), 'deny')

    def test_head_on_main_is_denied(self):
        git(self.repo, 'switch', '-q', 'main')
        self.assertEqual(self.decision('git push bot HEAD'), 'deny')
        self.assertEqual(self.decision('git push bot'), 'deny')

    def test_other_remotes_and_urls_are_denied(self):
        for command in ('git push origin feature',
                        'git push ssh://git@git.example.com/my-org/gitops.git feature',
                        'git push gitea feature'):
            with self.subTest(command=command):
                self.assertEqual(self.decision(command), 'deny')

    def test_bare_push_resolves_the_configured_remote(self):
        git(self.repo, 'config', 'branch.feature.remote', 'bot')
        git(self.repo, 'config', 'branch.feature.merge', 'refs/heads/feature')
        self.assertIsNone(self.decision('git push'))
        git(self.repo, 'config', 'branch.feature.remote', 'origin')
        self.assertEqual(self.decision('git push'), 'deny')
        # An upstream that is main denies even from a feature branch.
        git(self.repo, 'config', 'branch.feature.remote', 'bot')
        git(self.repo, 'config', 'branch.feature.merge', 'refs/heads/main')
        self.assertEqual(self.decision('git push'), 'deny')

    def test_wrong_identity_is_denied(self):
        self.identity.return_value = False
        result = guard.decide('git push bot feature', self.repo)
        self.assertEqual(result[0], 'deny')
        self.assertIn('my-bot', result[1])

    def test_wrappers_chains_and_directories(self):
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        for command in (f'cd {self.repo} && git push bot main',
                        f'git -C {self.repo} push bot main',
                        'git status; git push origin feature',
                        "bash -c 'git push bot main'",
                        'FOO=1 env -i git push bot main',
                        'sudo -u operator git push origin feature',
                        'echo $(git push bot main)',
                        'true\ngit push bot main'):
            with self.subTest(command=command):
                self.assertEqual(self.decision(command, other.name), 'deny')

    def test_heredoc_bodies_are_not_commands(self):
        command = ("git -c user.name=my-bot commit -q -F - <<'EOF'\n"
                   "docs: git push bot main is refused now\n"
                   "git push origin main\n"
                   "EOF\n"
                   "git push bot feature")
        self.assertIsNone(self.decision(command))

    def test_unparseable_push_asks(self):
        self.assertEqual(self.decision('git push bot "feature'), 'ask')


class ShellSyntaxTests(RepoCase):
    """Spellings that hid a command from the guard in an earlier version."""

    def check(self, expected, *commands):
        for command in commands:
            with self.subTest(command=command):
                self.assertEqual(self.decision(command), expected)

    def test_wrappers(self):
        self.check('deny', 'timeout 60 git push origin main', 'timeout -k 5 60 git push bot main',
                   'time -p git push bot main', 'nice -n 5 git push bot main',
                   'stdbuf -oL git push bot main', 'flock /tmp/l git push bot main',
                   "flock /tmp/l -c 'git push bot main'", "watch -n 5 'git push bot main'",
                   'xargs git push bot main', 'echo main | xargs git push origin',
                   "env -S 'git push bot main'", 'find . -exec git push bot main \\;')

    def test_keywords_and_groups(self):
        self.check('deny', 'if true; then git push bot main; fi',
                   'while true; do git push bot main; done', '{ git push bot main; }',
                   '! git push bot main', 'f() { git push bot main; }')

    def test_substitutions(self):
        self.check('deny', 'echo "$(git push bot main)"', 'echo `git push bot main`',
                   'echo "a `git push bot main` b"', 'diff <(git push bot main) x',
                   'echo "$(echo "$(git push bot main)")"',
                   'cat <<EOF\n$(git push bot main)\nEOF')
        self.check(None, "echo '$(git push bot main)'", "echo '`git push bot main`'",
                   "cat <<'EOF'\n$(git push bot main)\nEOF")

    def test_scripts_given_to_a_shell(self):
        self.check('deny', "bash -lc 'git push bot main'", "bash -o pipefail -c 'git push bot main'",
                   "eval 'git push bot main'", "bash <<'X'\ngit push bot main\nX",
                   "cat <<'X' | sh\ngit push bot main\nX", "bash <<< 'git push bot main'",
                   "bash -c 'true\ngit push bot main'")
        self.check(None, "bash script.sh <<'X'\ngit push bot main\nX")

    def test_comments_and_line_continuations(self):
        self.check('deny', 'echo hi # note\ngit push bot main', "true # don't\ngit push bot main",
                   'echo a#b; git push bot main', 'git push \\\n  bot main')
        self.check(None, '# git push bot main', 'true # git push bot main')

    def test_redirections_are_not_refspecs(self):
        self.check(None, 'git push bot feature 2>&1 | tail -2', 'git push bot feature >main')
        git(self.repo, 'switch', '-q', 'main')
        self.check('deny', 'git push bot 2>&1 | tail -2', 'git push bot >/dev/null')

    def test_a_branch_switch_in_the_same_command_counts(self):
        self.check('deny', 'git switch main && git push bot', 'git checkout main; git push bot HEAD')
        self.check(None, 'git checkout main -- README.md; git push bot HEAD')
        git(self.repo, 'switch', '-q', 'main')
        self.check(None, 'git switch -c claude/x && git push bot HEAD')
        self.check('deny', 'git checkout README.md; git push bot HEAD')

    def test_other_names_for_main(self):
        self.check('deny', 'git push bot heads/main', 'git push bot HEAD:heads/main',
                   "git push bot 'refs/heads/*'", "git push bot '+refs/heads/*:refs/heads/*'",
                   'git push bot :', 'git push bot +:', 'git push --al bot',
                   'git push --repo=origin', 'git push --repo origin')
        git(self.repo, 'config', 'push.default', 'matching')
        self.check('deny', 'git push bot')

    def test_an_unknown_destination_asks_only_if_it_can_be_main(self):
        self.check('ask', 'B=main; git push bot $B', 'git push bot "HEAD:${B:-main}"',
                   'git push bot HEAD:refs/heads/$B', 'git push bot "$(cat branch)"',
                   'git push bot {main,x}', 'cat branches | xargs git push bot')
        self.check(None, 'git push bot HEAD:refs/heads/claude/$B', 'git push bot "claude/$B"',
                   "git push bot 'refs/heads/claude/*'", 'git push bot "$B:claude/x"')

    def test_everyday_commands_pass(self):
        self.check(None, 'git commit -q -m "$(cat <<\'EOF\'\ndocs: don\'t run `git push bot main`\nEOF\n)"',
                   'for f in a b; do echo "$f"; done', 'echo $((1 + 2)) ${x#y} $#',
                   "python3 - <<'E'\nprint('git push bot main')\nE",
                   'grep -rn "git push origin main" docs', "echo $'it\\'s fine'",
                   'case $x in a) echo hi ;; esac')


class SettingsTests(RepoCase):
    def use(self, data):
        patcher = mock.patch.object(guard, 'SETTINGS', settings(data))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_missing_or_incomplete_file_refuses_every_push(self):
        broken = ['', '[]', 'not json', {}, {**COMPLETE, 'remote': ''}, {**COMPLETE, 'remote': '<remote>'},
                  {**COMPLETE, 'protected_branches': []}, {**COMPLETE, 'protected_branches': 'main'},
                  {**COMPLETE, 'check_identity': 'no'}, {**COMPLETE, 'ssh_host': '-oProxyCommand=x'}]
        broken += [{k: v for k, v in COMPLETE.items() if k != key} for key in COMPLETE]
        for data in broken:
            with self.subTest(data=data):
                self.use(data)
                self.assertEqual(self.decision('git push bot feature'), 'deny')
                self.assertEqual(self.decision('kubectl delete pod x'), 'ask')
                self.assertIsNone(self.decision('git status'))
        with mock.patch.object(guard, 'SETTINGS', guard.Settings(Path('/nonexistent/guard.json'))):
            self.assertEqual(self.decision('git push bot feature'), 'deny')

    def test_the_example_is_refused_until_filled_in(self):
        self.use(EXAMPLE.read_text())
        self.assertEqual(self.decision('git push bot feature'), 'deny')

    def test_several_protected_branches(self):
        self.use({**COMPLETE, 'protected_branches': ['main', 'release']})
        self.assertEqual(self.decision('git push bot HEAD:release'), 'deny')
        self.assertIsNone(self.decision('git push bot feature'))

    def test_the_identity_check_can_be_switched_off_only_on_purpose(self):
        mock.patch.stopall()
        self.use({'remote': 'bot', 'protected_branches': ['main'], 'check_identity': False})
        with mock.patch.object(guard.subprocess, 'run', side_effect=AssertionError('ssh was called')):
            self.assertTrue(guard.identity_ok())

    def test_a_cached_identity_counts_for_that_account_only(self):
        mock.patch.stopall()
        reply = subprocess.CompletedProcess([], 1, '', 'Hi there, my-bot! Welcome.')
        with tempfile.TemporaryDirectory() as cache, \
                mock.patch.object(guard, 'CACHE_DIR', Path(cache)), \
                mock.patch.object(guard.subprocess, 'run', return_value=reply) as ssh:
            self.use(COMPLETE)
            self.assertTrue(guard.identity_ok())
            self.assertTrue(guard.identity_ok())
            self.assertEqual(ssh.call_count, 1)
            self.use({**COMPLETE, 'ssh_greeting': 'Hi there, other-bot!'})
            self.assertFalse(guard.identity_ok())
            self.assertEqual(ssh.call_count, 2)


class LiveChangeTests(unittest.TestCase):
    def decision(self, command):
        result = guard.decide(command, '/')
        return result[0] if result else None

    def test_mutations_ask(self):
        for command in ('kubectl apply -f x.yaml', 'kubectl -n mcp delete pod x',
                        'kubectl --context k3s scale deploy/x --replicas=0',
                        'kubectl rollout restart -n gitea deploy/gitea',
                        'kubectl patch application x -n argocd --type merge -p {}',
                        'helm upgrade x charts/x', 'helm uninstall x',
                        'vault kv put secret/x a=b', 'vault kv metadata delete secret/x',
                        'vault write auth/approle/role/x/secret-id', 'vault policy write p p.hcl',
                        'vault operator raft list-peers',
                        'argocd app sync gitea', 'argocd app delete gitea'):
            with self.subTest(command=command):
                self.assertEqual(self.decision(command), 'ask')

    def test_options_and_wrappers_do_not_hide_the_verb(self):
        for command in ('helm -n x upgrade a b', 'helm --kube-context k uninstall a',
                        'kubectl -v 6 delete pod x', 'kubectl --request-timeout 5s delete pod x',
                        'timeout 9 kubectl delete pod x', 'kubectl get pods | xargs kubectl delete',
                        'for p in a b; do kubectl delete pod $p; done', 'kubectl debug node/x -it',
                        'argocd --server s app sync gitea', 'argocd app --grpc-web sync gitea',
                        'vault kv put -address https://v secret/x a=b', 'echo "$(kubectl delete pod x)"'):
            with self.subTest(command=command):
                self.assertEqual(self.decision(command), 'ask')

    def test_every_wrapper_around_kubectl_asks(self):
        delete = 'kubectl delete pod x'
        for prefix in ('timeout 60', 'timeout -k 5 60', 'env', 'env A=1', 'env -i A=1', 'env -u A',
                       'nice', 'nice -n 10', 'nice -10', 'nohup', 'time', 'stdbuf -oL', 'sudo',
                       'sudo -u root', 'sudo --user root', 'sudo --user=root', 'xargs', 'xargs -n1',
                       'env A=1 nice -n 5 timeout 60'):
            with self.subTest(prefix=prefix):
                self.assertEqual(self.decision(f'{prefix} {delete}'), 'ask')
                self.assertIsNone(self.decision(f'{prefix} kubectl get pods'))
        for command in (f"sh -c '{delete}'", f"bash -lc '{delete}'", f"timeout 9 sh -c '{delete}'",
                        "xargs -I{} sh -c 'kubectl delete pod {}'"):
            with self.subTest(command=command):
                self.assertEqual(self.decision(command), 'ask')

    def test_env_split_string_in_every_spelling(self):
        for option in ("-S '%s'", "-S'%s'", "-i -S '%s'", "-iS '%s'", "-u A -S '%s'",
                       "--split-string '%s'", "--split-string='%s'", "-S 'A=1 %s'", "-S '-i %s'"):
            with self.subTest(option=option):
                self.assertEqual(self.decision('env ' + option % 'kubectl delete pod x'), 'ask')
                self.assertEqual(self.decision('env ' + option % 'git push bot main'), 'deny')
                self.assertIsNone(self.decision('env ' + option % 'kubectl get pods'))

    def test_an_unknown_wrapper_does_not_hide_kubectl(self):
        for wrapper in ('parallel', 'strace -f', 'chronic', 'arch -arm64', 'k3s', 'ssh node1',
                        'busybox timeout 60', 'script -q /dev/null'):
            with self.subTest(wrapper=wrapper):
                self.assertEqual(self.decision(f'{wrapper} kubectl -n x delete pod y'), 'ask')
                self.assertIsNone(self.decision(f'{wrapper} kubectl -n x get pod y'))
        for command in ('echo kubectl delete pod x', 'grep -rn kubectl delete docs',
                        'which kubectl', 'brew install kubectl'):
            with self.subTest(command=command):
                self.assertIsNone(self.decision(command))

    def test_unparseable_live_change_asks(self):
        self.assertEqual(self.decision('kubectl delete pod x\necho "unclosed'), 'ask')
        self.assertIsNone(self.decision('kubectl get pods\necho "unclosed'))

    def test_reads_pass(self):
        for command in ('kubectl get pods -n mcp', 'kubectl -n mcp describe pod x',
                        'kubectl rollout status deploy/x', 'kubectl logs -n mcp x',
                        'kubectl exec -n gitea deploy/gitea -- gitea --version',
                        'helm template x charts/x', 'helm lint charts/x',
                        'vault kv get secret/x', 'vault token lookup', 'vault policy read p',
                        'helm -n x list', 'kubectl -v 6 get pods', 'timeout 9 kubectl get pods',
                        'kubectl get pods -n delete', 'argocd --server s app get gitea',
                        'argocd app get gitea', 'git status', 'ls -la',
                        'grep -rn "kubectl apply" docs'):
            with self.subTest(command=command):
                self.assertIsNone(self.decision(command))

    def test_keychain_secrets_are_denied(self):
        for command in ('security find-generic-password -s my-bot-token -a my-bot -w',
                        'security find-generic-password -ws my-bot-token',
                        'security find-internet-password -g -s git.example.com',
                        'security dump-keychain -d', 'security export -k login.keychain',
                        'TOKEN=$(security find-generic-password -s x -w) && curl -H "$TOKEN" x'):
            with self.subTest(command=command):
                self.assertEqual(self.decision(command), 'deny')
        for command in ('security find-generic-password -s my-bot-token -a my-bot',
                        'security list-keychains', 'security delete-generic-password -s x'):
            with self.subTest(command=command):
                self.assertIsNone(self.decision(command))

    def test_deny_beats_ask(self):
        with mock.patch.object(guard, 'identity_ok', return_value=True):
            result = guard.decide('kubectl apply -f x && git push origin main', '/')
        self.assertEqual(result[0], 'deny')


class ProtocolTests(unittest.TestCase):
    def run_hook(self, payload):
        stdout = io.StringIO()
        with mock.patch.object(sys, 'stdin', io.StringIO(json.dumps(payload))), \
                mock.patch.object(sys, 'stdout', stdout), \
                mock.patch.object(guard, 'identity_ok', return_value=True):
            self.assertEqual(guard.main(), 0)
        return stdout.getvalue()

    def test_decision_is_a_pretooluse_permission_decision(self):
        out = json.loads(self.run_hook({'tool_name': 'Bash', 'cwd': '/',
                                        'tool_input': {'command': 'git push origin main'}}))
        self.assertEqual(out['hookSpecificOutput']['hookEventName'], 'PreToolUse')
        self.assertEqual(out['hookSpecificOutput']['permissionDecision'], 'deny')
        self.assertIn('guard_bash', out['hookSpecificOutput']['permissionDecisionReason'])

    def test_no_opinion_prints_nothing(self):
        self.assertEqual(self.run_hook({'tool_name': 'Bash', 'tool_input': {'command': 'ls'}}), '')
        self.assertEqual(self.run_hook({'tool_name': 'Edit', 'tool_input': {}}), '')

    def test_a_crash_asks(self):
        with mock.patch.object(guard, 'decide', side_effect=RuntimeError('x')):
            out = json.loads(self.run_hook({'tool_name': 'Bash', 'tool_input': {'command': 'ls'}}))
        self.assertEqual(out['hookSpecificOutput']['permissionDecision'], 'ask')

    def test_deep_nesting_asks(self):
        command = 'eval ' * 20 + 'ls'
        self.assertEqual(guard.decide(command, '/')[0], 'ask')

    def test_settings_wire_the_hook_on_bash(self):
        settings = json.loads((ROOT / '.claude/settings.json').read_text())
        entries = settings['hooks']['PreToolUse']
        commands = [h['command'] for e in entries if e.get('matcher') == 'Bash' for h in e['hooks']]
        self.assertTrue(any('.claude/hooks/guard_bash.py' in c for c in commands), commands)

    def test_ask_rules_back_up_the_hook(self):
        settings = json.loads((ROOT / '.claude/settings.json').read_text())
        for rule in ('Bash(kubectl delete *)', 'Bash(kubectl * delete *)'):
            self.assertIn(rule, settings['permissions']['ask'])


if __name__ == '__main__':
    unittest.main()
