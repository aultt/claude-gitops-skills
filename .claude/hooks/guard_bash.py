#!/usr/bin/env python3
"""PreToolUse guard for Claude Code Bash calls.

Turns push and live-change rules into checks that Claude Code runs before each command:

  deny  `git push` to a protected branch (any spelling: main, HEAD:main,
        refs/heads/main, +x:main, --delete main, a bare push from main), or
        with --all / --mirror;
  deny  `git push` to any remote other than the one in guard.json;
  deny  a push when `ssh -T <ssh_host>` does not greet the bot account (your
        own key can be used by accident, and that push succeeds too);
  deny  every push while guard.json is missing or incomplete;
  deny  reading secrets out of the macOS Keychain (`security find-*-password`
        with -w/-g, `dump-keychain`, `export`);
  ask   commands that change the live cluster or its secrets: mutating
        kubectl, helm, vault and argocd subcommands;
  ask   a push whose destination is a variable or comes from stdin, when it
        could turn out to be a protected branch.

It reads a command the way the shell does: comments, line continuations,
redirections, `$(...)`, backticks, heredocs, `if`/`{`/`!`, wrappers such as
`timeout` or `xargs`, and scripts given to `bash -c` or `eval`. After a command it
does not know, such as `parallel`, it still looks for a mutating kubectl. It cannot see
what a variable holds, what another program or script file runs, or a Git alias.

Everything else gets no opinion and goes through the normal permission flow.
This catches mistakes, not intent. It is a guardrail, not a sandbox: branch
protection and a restricted bot account are the real controls. Input is the hook
JSON on stdin; output is a PreToolUse permission decision on stdout. Settings:
.claude/guard.json, see .claude/README.md.
"""
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

CONFIG = Path(__file__).resolve().parent.parent / 'guard.json'
CACHE_DIR = Path(os.environ.get('XDG_CACHE_HOME', Path.home() / '.cache')) / 'claude-guard-bash'
IDENTITY_TTL = 600

SEPARATORS = {';', '&&', '||', '|', '&', '(', ')', '|&', ';;'}
KEYWORDS = {'if', 'then', 'else', 'elif', 'do', 'while', 'until', '!', '{', 'coproc'}
SHELLS = {'bash', 'sh', 'zsh', 'dash', 'ksh'}
SHELL_OPTS_WITH_VALUE = {'--rcfile', '--init-file'}
# Commands that run the rest of their arguments: the options that take a value, and how
# many words of their own come before the command (timeout DURATION, flock FILE).
WRAPPERS = {
    'sudo': ({'-u', '-g', '-h', '-p', '-C', '-D', '-R', '-r', '-t', '-T', '-U', '--user', '--group',
              '--host', '--prompt', '--close-from', '--chdir', '--chroot', '--role', '--type',
              '--command-timeout', '--other-user'}, 0),
    'doas': ({'-u', '-C'}, 0),
    'env': ({'-u', '-C', '-P', '--unset', '--chdir'}, 0),
    'command': (set(), 0), 'builtin': (set(), 0), 'nohup': (set(), 0), 'setsid': (set(), 0),
    'exec': ({'-a'}, 0),
    'time': ({'-f', '-o'}, 0),
    'timeout': ({'-s', '-k', '--signal', '--kill-after'}, 1),
    'gtimeout': ({'-s', '-k', '--signal', '--kill-after'}, 1),
    'nice': ({'-n', '--adjustment'}, 0),
    'ionice': ({'-c', '-n', '--class', '--classdata'}, 0),
    'stdbuf': ({'-i', '-o', '-e', '--input', '--output', '--error'}, 0),
    'caffeinate': ({'-t', '-w'}, 0),
    'flock': ({'-w', '-E', '--timeout', '--conflict-exit-code'}, 1),
    'watch': ({'-n', '--interval'}, 0),
    'xargs': ({'-I', '-J', '-R', '-S', '-n', '-P', '-L', '-d', '-a', '-E', '-s', '--max-args',
               '--max-procs', '--max-lines', '--delimiter', '--arg-file', '--max-chars'}, 0),
}
# Commands that only print or search their arguments, so `echo kubectl delete` runs nothing.
NOT_WRAPPERS = {'echo', 'printf', 'grep', 'egrep', 'fgrep', 'rg', 'ag', 'man', 'which', 'type',
                'whereis', 'whatis', 'apropos', 'tldr'}
FIND_EXEC = {'-exec', '-execdir', '-ok', '-okdir'}
MAX_DEPTH = 8

GIT_OPTS_WITH_VALUE = {'-C', '-c', '--git-dir', '--work-tree', '--namespace', '--exec-path',
                       '--config-env'}
PUSH_OPTS_WITH_VALUE = {'-o', '--push-option', '--receive-pack', '--exec'}
PUSH_EVERYTHING = ('--all', '--mirror', '--branches')
# What the shell fills in later: ${x}, $x, $1, {a,b}. Group 1 of EXPANSION is a glob.
EXPANSION = re.compile(r'(\*)|\$\{[^}]*\}|\$\w+|\$[@*#?!$-]|\{[^}]*\}')

KUBECTL_OPTS_WITH_VALUE = {
    '-n', '--namespace', '--context', '--kubeconfig', '-s', '--server', '--cluster', '--user', '--as',
    '--as-group', '--as-uid', '--token', '-l', '-v', '--v', '--vmodule', '--request-timeout',
    '--cache-dir', '--certificate-authority', '--client-certificate', '--client-key',
    '--tls-server-name', '--username', '--password', '--profile', '--profile-output',
    '--log-flush-frequency', '--kuberc'}
KUBECTL_MUTATING = {'apply', 'create', 'delete', 'edit', 'patch', 'replace', 'scale', 'autoscale',
                    'label', 'annotate', 'taint', 'cordon', 'uncordon', 'drain', 'set', 'expose',
                    'run', 'cp', 'debug'}
KUBECTL_ROLLOUT_MUTATING = {'restart', 'undo', 'pause', 'resume'}
HELM_OPTS_WITH_VALUE = {
    '-n', '--namespace', '--kube-context', '--kubeconfig', '--kube-apiserver', '--kube-as-group',
    '--kube-as-user', '--kube-ca-file', '--kube-tls-server-name', '--kube-token', '--burst-limit',
    '--qps', '--registry-config', '--repository-cache', '--repository-config', '--content-cache'}
HELM_MUTATING = {'install', 'upgrade', 'uninstall', 'delete', 'rollback'}
VAULT_OPTS_WITH_VALUE = {
    '-address', '-agent-address', '-namespace', '-ns', '-ca-cert', '-ca-path', '-client-cert',
    '-client-key', '-tls-server-name', '-mount', '-format', '-header', '-mfa', '-wrap-ttl'}
VAULT_MUTATING = {
    'write': None, 'delete': None, 'operator': None, 'unwrap': None,
    'kv': {'put', 'patch', 'delete', 'destroy', 'undelete', 'rollback', 'metadata'},
    'policy': {'write', 'delete'},
    'auth': {'enable', 'disable', 'tune', 'move'},
    'secrets': {'enable', 'disable', 'move', 'tune'},
    'token': {'create', 'revoke'},
    'lease': {'revoke'},
}
ARGOCD_OPTS_WITH_VALUE = {
    '--server', '--auth-token', '--config', '-H', '--header', '--argocd-context', '--kube-context',
    '--client-crt', '--client-crt-key', '--server-crt', '--controller-name', '--server-name',
    '--repo-server-name', '--redis-name', '--redis-haproxy-name', '--redis-compress',
    '--port-forward-namespace', '--http-retry-max', '--logformat', '--loglevel',
    '--grpc-web-root-path', '-N', '--app-namespace'}
ARGOCD_MUTATING = {
    'app': {'sync', 'delete', 'rollback', 'set', 'unset', 'patch', 'patch-resource', 'create',
            'edit', 'terminate-op', 'delete-resource', 'actions'},
    'cluster': {'add', 'rm', 'set'}, 'repo': {'add', 'rm'}, 'proj': None, 'account': None,
}

# Only for a command that cannot be parsed.
LIVE_CHANGE = re.compile(r'\b(?:kubectl|helm|argocd|vault)\b[^\n;|&]*\s(?:%s)\b' % '|'.join(sorted(
    KUBECTL_MUTATING | KUBECTL_ROLLOUT_MUTATING | HELM_MUTATING | ARGOCD_MUTATING['app']
    | {'put', 'write'})))

KEYCHAIN_DUMPS = {'dump-keychain', 'export', 'export-item'}
KEYCHAIN_FINDS = {'find-generic-password', 'find-internet-password'}

class Settings:
    """guard.json. `error` says what is wrong with it; every push is refused until it is empty."""

    def __init__(self, path):
        self.remote, self.branches, self.check_identity = '', {'main', 'master'}, True
        self.ssh_host = self.ssh_greeting = self.error = ''
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            self.remote = self.text(data, 'remote')
            branches = data.get('protected_branches')
            if not isinstance(branches, list) or not branches \
                    or not all(isinstance(b, str) and b for b in branches):
                raise ValueError('`protected_branches` must be a list of branch names')
            self.branches = set(branches)
            self.check_identity = data.get('check_identity', True)
            if not isinstance(self.check_identity, bool):
                raise ValueError('`check_identity` must be true or false')
            if self.check_identity:
                self.ssh_host = self.text(data, 'ssh_host')
                self.ssh_greeting = self.text(data, 'ssh_greeting')
        except FileNotFoundError:
            self.error = 'it does not exist (copy guard.example.json and fill it in)'
        except (OSError, ValueError, AttributeError) as error:
            self.error = str(error)

    @staticmethod
    def text(data, key):
        value = data.get(key)
        if not isinstance(value, str) or not value.strip() or '<' in value or value.startswith('-'):
            raise ValueError(f'`{key}` is missing, empty or still a placeholder')
        return value


SETTINGS = Settings(CONFIG)


HEREDOC = re.compile(r"<<(-?)[ \t]*(?:'([^']+)'|\"([^\"]+)\"|\\?([^\s;&|<>()'\"]+))")
PLACEHOLDER = '${_}'  # stands for the output of a command substitution


class Parsed:
    """A script with everything shlex cannot handle taken out of `text`."""

    def __init__(self):
        self.text = ''        # comments, continuations, heredoc bodies and substitutions removed
        self.nested = []      # Parsed scripts of $(...), `...`, <(...) and >(...)
        self.heredocs = []    # (the line that reads it, its body)


class Reader:
    """Reads shell text once, left to right, and keeps track of the quotes."""

    def __init__(self, source):
        self.source, self.at = source, 0

    def script(self, closer=''):
        """Read up to an unquoted `closer`, or to the end."""
        parsed, out, pending = Parsed(), [], []
        line_start, depth, source = 0, 0, self.source
        while self.at < len(source):
            char, pair = source[self.at], source[self.at:self.at + 2]
            if char == closer and depth == 0:
                break
            if pair == '\\\n':
                self.at += 2
            elif char == '\\':
                out.append(pair)
                self.at += 2
            elif char == "'":
                end = source.find("'", self.at + 1)
                if end < 0:
                    raise ValueError('no closing quote')
                out.append(source[self.at:end + 1])
                self.at = end + 1
            elif pair == "$'":
                out.append(self.ansi_quoted())
            elif char == '"':
                self.at += 1
                out.append('"' + self.double_quoted(parsed, '"') + '"')
                self.at += 1
            elif pair in ('$(', '<(', '>(') or char == '`':
                out.append(self.substitution(parsed))
            elif char == '#' and (not out or out[-1][-1:] in ' \t;&|()'):
                while self.at < len(source) and source[self.at] != '\n':
                    self.at += 1
            elif source.startswith('<<<', self.at):
                out.append('<<<')
                self.at += 3
            elif pair == '<<' and HEREDOC.match(source, self.at):
                match = HEREDOC.match(source, self.at)
                quoted = match.group(2) or match.group(3)
                pending.append((quoted or match.group(4), bool(quoted) or '\\' in match.group(0),
                                bool(match.group(1))))
                self.at = match.end()
            elif char == '\n':
                self.at += 1
                line = ''.join(out[line_start:])
                for delimiter, literal, tabs in pending:
                    body = self.heredoc_body(delimiter, tabs)
                    parsed.heredocs.append((line, body))
                    if not literal:  # the shell runs substitutions in this body
                        Reader(body).double_quoted(parsed, '')
                pending = []
                out.append(' ; ')
                line_start = len(out)
            else:
                depth += (char == '(') - (char == ')')
                out.append(char)
                self.at += 1
        if closer and self.at >= len(source):
            raise ValueError(f'no closing {closer}')
        parsed.text = ''.join(out)
        return parsed

    def ansi_quoted(self):
        start = self.at = self.at + 2
        while self.at < len(self.source) and self.source[self.at] != "'":
            self.at += 2 if self.source[self.at] == '\\' else 1
        if self.at >= len(self.source):
            raise ValueError('no closing quote')
        self.at += 1
        return "'" + self.source[start:self.at - 1].replace("\\'", '').replace('\\n', '\n') + "'"

    def double_quoted(self, parsed, closer):
        """The text up to `closer`; also used for a heredoc body, which follows the same rules."""
        out = []
        while self.at < len(self.source):
            char, pair = self.source[self.at], self.source[self.at:self.at + 2]
            if char == closer:
                return ''.join(out)
            if pair == '\\\n':
                self.at += 2
            elif char == '\\':
                out.append(pair)
                self.at += 2
            elif pair == '$(' or char == '`':
                out.append(self.substitution(parsed))
            else:
                out.append(char)
                self.at += 1
        if closer:
            raise ValueError('no closing quote')
        return ''.join(out)

    def substitution(self, parsed):
        if self.source[self.at] == '`':
            end = self.at + 1
            while end < len(self.source) and self.source[end] != '`':
                end += 2 if self.source[end] == '\\' else 1
            if end >= len(self.source):
                raise ValueError('no closing backtick')
            inner = re.sub(r'\\([`\\$])', r'\1', self.source[self.at + 1:end])
            parsed.nested.append(Reader(inner).script())
            self.at = end + 1
        else:
            self.at += 2
            parsed.nested.append(self.script(')'))
            self.at += 1
        return PLACEHOLDER

    def heredoc_body(self, delimiter, tabs):
        lines = []
        while self.at < len(self.source):
            end = self.source.find('\n', self.at)
            end = len(self.source) if end < 0 else end
            line = self.source[self.at:end]
            self.at = end + 1
            if (line.lstrip('\t') if tabs else line) == delimiter:
                break
            lines.append(line)
        self.at = min(self.at, len(self.source))
        return '\n'.join(lines)


def segments(text):
    """Simple commands of a Parsed.text as (words, here-strings), without redirections."""
    lexer = shlex.shlex(text, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ''
    result, words, strings, redirect = [], [], [], ''
    for token in lexer:
        if redirect:
            if redirect == '<<<':
                strings.append(token)
            redirect = ''
        elif token and set(token) <= set('<>&|') and set(token) & set('<>'):
            redirect = token
            if words and words[-1].isdigit():
                words.pop()  # the file descriptor in `2>&1`
        elif token in SEPARATORS or (token and set(token) <= set(';&|()')):
            if words:
                result.append((words, strings))
            words, strings = [], []
        else:
            words.append(token)
    if words:
        result.append((words, strings))
    return result


def skip_options(words, with_value):
    """Index of the first word that is not an option or an option's value."""
    i = 0
    while i < len(words) and words[i].startswith('-') and words[i] != '-':
        if words[i] == '--':
            return i + 1
        i += 2 if words[i] in with_value else 1
    return i


def env_split_string(args):
    """The `env` arguments with -S/--split-string split into words, or None without that option."""
    i = 0
    while i < len(args) and args[i].startswith('-') and args[i] != '--':
        word, value, used = args[i], None, 1
        if word.startswith('--split-string='):
            value = word.split('=', 1)[1]
        elif word == '--split-string':
            value, used = ''.join(args[i + 1:i + 2]), 2
        elif word in ('--unset', '--chdir'):
            used = 2
        elif not word.startswith('--'):
            for at, flag in enumerate(word[1:], 2):
                if flag in 'SuCP':  # the value is the rest of this word, or the next word
                    used = 1 if word[at:] else 2
                    if flag == 'S':
                        value = word[at:] or ''.join(args[i + 1:i + 2])
                    break
        if value is not None:
            try:
                split = shlex.split(value)
            except ValueError:
                split = value.split()
            return split + args[i + used:]
        i += used
    return None


def strip_prefixes(words):
    """(command words, whether xargs adds more) without keywords, VAR=value and wrappers."""
    from_stdin = False
    while words:
        tool = os.path.basename(words[0])
        if words[0] in KEYWORDS or re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*\+?=.*', words[0], re.S):
            words = words[1:]
        elif tool in WRAPPERS:
            with_value, own_words = WRAPPERS[tool]
            rest = words[1:]
            if tool == 'env':
                split = env_split_string(rest)
                if split is not None:
                    words = ['env', *split]
                    continue
            if tool == 'flock' and '-c' in rest:
                words = ['sh', *rest[rest.index('-c'):]]
                continue
            rest = rest[skip_options(rest, with_value) + own_words:]
            if tool == 'watch' and rest:  # watch gives its arguments to `sh -c`
                return ['sh', '-c', ' '.join(rest)], from_stdin
            from_stdin = from_stdin or tool == 'xargs'
            words = rest
        else:
            break
    return words, from_stdin


def shell_script(words):
    """What `bash -c SCRIPT` runs; None when the shell reads its script from stdin; '' for a file."""
    i, inline = 1, False
    while i < len(words) and words[i][:1] in ('-', '+') and len(words[i]) > 1:
        word = words[i]
        if word == '--':
            i += 1
            break
        short = not word.startswith('--')
        inline = inline or (short and 'c' in word)
        i += 2 if word in SHELL_OPTS_WITH_VALUE or (short and word[-1] in 'oO') else 1
    if i >= len(words) or words[i] == '-':
        return None
    return words[i] if inline else ''


def git_output(cwd, *args):
    try:
        result = subprocess.run(['git', '-C', cwd, *args], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ''
    return result.stdout.strip() if result.returncode == 0 else ''


def current_branch(cwd):
    return git_output(cwd, 'symbolic-ref', '--short', '-q', 'HEAD')


def default_push(cwd, branch):
    """(remote, destination branch) that a bare `git push` would use from `branch`."""
    remote = (git_output(cwd, 'config', f'branch.{branch}.pushRemote')
              or git_output(cwd, 'config', 'remote.pushDefault')
              or git_output(cwd, 'config', f'branch.{branch}.remote') or 'origin')
    merge = git_output(cwd, 'config', f'branch.{branch}.merge')
    destination = merge.removeprefix('refs/heads/') if merge else branch
    return remote, destination


def protected_by(destination):
    """The protected branch this destination names: (branch, 'deny' | 'ask'), or None.

    'ask' when only the shell knows the name, for example `$BRANCH`. `claude/$x` is fine:
    whatever $x holds, it is not main.
    """
    pattern, last, unknown = '', 0, False
    for match in EXPANSION.finditer(destination):
        pattern += re.escape(destination[last:match.start()]) + '.*'
        unknown = unknown or not match.group(1)
        last = match.end()
    pattern += re.escape(destination[last:])
    for branch in sorted(SETTINGS.branches):
        if any(re.fullmatch(pattern, prefix + branch) for prefix in ('', 'heads/', 'refs/heads/')):
            return branch, 'ask' if unknown else 'deny'
    return None


def destination_of(refspec, branch):
    refspec = re.sub(r'\$\{[^}]*\}', PLACEHOLDER, refspec).lstrip('+')
    target = refspec.split(':', 1)[1] if ':' in refspec else refspec
    return branch if target in ('HEAD', '@') else target


def identity_ok():
    if not SETTINGS.check_identity:
        return True
    # One file per identity, so that another repo's bot never counts for this one.
    identity = f'{SETTINGS.ssh_host} {SETTINGS.ssh_greeting}'.encode()
    cache = CACHE_DIR / hashlib.sha256(identity).hexdigest()[:16]
    try:
        if time.time() - cache.stat().st_mtime < IDENTITY_TTL:
            return True
    except OSError:
        pass
    try:
        result = subprocess.run(['ssh', '-T', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8',
                                 SETTINGS.ssh_host], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return False
    if SETTINGS.ssh_greeting in result.stdout + result.stderr:
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.touch()
        except OSError:
            pass
        return True
    return False


def check_push(args, cwd, verdicts, branch, from_stdin):
    if SETTINGS.error:
        verdicts.append(('deny', f'every git push is refused until .claude/guard.json is right: '
                                 f'{SETTINGS.error}.'))
        return
    positional, repo, i = [], '', 0
    while i < len(args):
        word = args[i]
        if len(word) > 2 and any(option.startswith(word) for option in PUSH_EVERYTHING):
            verdicts.append(('deny', f'git push {word} would also push protected branches; push one branch to '
                                     f'`{SETTINGS.remote}` instead'))
            return
        if word == '--repo' or word.startswith('--repo='):
            repo = word[7:] if '=' in word else ''.join(args[i + 1:i + 2])
            i += 1 if '=' in word else 2
        elif word in PUSH_OPTS_WITH_VALUE:
            i += 2
        else:
            if not word.startswith('-'):
                positional.append(word)
            i += 1
    default_remote, default_destination = default_push(cwd, branch)
    remote, refspecs = (positional[0], positional[1:]) if positional else (repo or default_remote, [])
    if any(refspec in (':', '+:') for refspec in refspecs) or (
            not refspecs and git_output(cwd, 'config', 'push.default') == 'matching'):
        verdicts.append(('deny', 'this git push sends every matching branch, protected ones too; push one '
                                 f'branch to `{SETTINGS.remote}` instead'))
        return
    destinations = [destination_of(r, branch) for r in refspecs] or [default_destination]
    hits = [hit for hit in map(protected_by, destinations) if hit]
    for name, _ in [hit for hit in hits if hit[1] == 'deny'][:1]:
        verdicts.append(('deny', f'git push to {name} is refused: it only changes through a '
                                 'pull request that a person merges. Push a feature branch instead.'))
        return
    if remote != SETTINGS.remote:
        verdicts.append(('deny', f'git push to remote `{remote}` is refused: push through the bot '
                                 f'account\'s remote, `{SETTINGS.remote}`.'))
        return
    if hits or (from_stdin and not refspecs):
        verdicts.append(('ask', 'cannot tell which branch this git push writes to, and it could be a '
                                'protected one; name the branch, or confirm it.'))
    if not identity_ok():
        verdicts.append(('deny', f'`ssh -T {SETTINGS.ssh_host}` did not answer '
                                 f'"{SETTINGS.ssh_greeting}", so this push might use another '
                                 'account. Fix the SSH host entry first.'))


def check_git(words, state, verdicts, from_stdin):
    args, cwd, i = words[1:], state.cwd, 0
    while i < len(args) and args[i].startswith('-'):
        option = args[i]
        if option in GIT_OPTS_WITH_VALUE and i + 1 < len(args):
            if option == '-C':
                cwd = os.path.join(cwd, os.path.expanduser(args[i + 1]))
            i += 2
        else:
            i += 1
    verb, rest = ''.join(args[i:i + 1]), args[i + 1:]
    cwd = os.path.normpath(cwd)
    if verb == 'push':
        branch = state.branches.get(cwd) or current_branch(cwd)
        check_push(rest, cwd, verdicts, branch, from_stdin)
    elif verb in ('switch', 'checkout') and '--' not in rest:
        # A later push in the same command starts from this branch, not from today's.
        names = [w for w in rest if not w.startswith('-')]
        creates = any(w in ('-c', '-C', '-b', '-B', '--create', '--force-create') for w in rest)
        if names and (creates or git_output(cwd, 'rev-parse', '--verify', '-q',
                                            f'refs/heads/{names[0]}')):
            state.branches[cwd] = names[0]


def first_word(args, with_value):
    i = 0
    while i < len(args):
        if args[i] in with_value:
            i += 2
        elif args[i].startswith('-'):
            i += 1
        else:
            return i
    return None


def check_kubectl(words, verdicts):
    args = words[1:]
    i = first_word(args, KUBECTL_OPTS_WITH_VALUE)
    if i is None:
        return
    verb = args[i]
    rest = args[i + 1:]
    j = first_word(rest, KUBECTL_OPTS_WITH_VALUE)
    sub = rest[j] if j is not None else ''
    if verb in KUBECTL_MUTATING or (verb == 'rollout' and sub in KUBECTL_ROLLOUT_MUTATING):
        verdicts.append(('ask', f'`kubectl {verb}` changes the live cluster outside GitOps; '
                                'confirm it, or make the change in a PR.'))


def check_nested(words, table, with_value, tool, verdicts):
    args, rest = [], words[1:]
    while len(args) < 2:
        i = first_word(rest, with_value)
        if i is None:
            break
        args.append(rest[i])
        rest = rest[i + 1:]
    if not args or args[0] not in table:
        return
    subs = table[args[0]]
    if subs is None or (len(args) > 1 and args[1] in subs):
        shown = ' '.join(args[:2] if subs else args[:1])
        verdicts.append(('ask', f'`{tool} {shown}` changes live state; confirm it.'))


def check_keychain(words, verdicts):
    args = words[1:]
    sub = next((w for w in args if not w.startswith('-')), '')
    reveals = any(w in ('-w', '-g') or (w.startswith('-') and not w.startswith('--')
                                        and ('w' in w[1:] or 'g' in w[1:])) for w in args)
    if sub in KEYCHAIN_DUMPS or (sub in KEYCHAIN_FINDS and reveals):
        verdicts.append(('deny', f'`security {sub}` would print secrets from the Keychain.'))


class State:
    """What earlier commands in the same call changed."""

    def __init__(self, cwd):
        self.cwd = cwd
        self.branches = {}  # directory -> branch checked out by this call


def check_segment(words, strings, state, verdicts, depth):
    words, from_stdin = strip_prefixes(words)
    if not words:
        return
    tool = os.path.basename(words[0])
    if tool == 'cd':
        target = words[1] if len(words) > 1 else '~'
        state.cwd = os.path.normpath(os.path.join(state.cwd, os.path.expanduser(target)))
    elif tool in SHELLS:
        script = shell_script(words)
        for text in strings if script is None else [script]:
            evaluate(text, state, verdicts, depth + 1)
    elif tool == 'eval':
        evaluate(' '.join(words[1:]), state, verdicts, depth + 1)
    elif tool == 'find':
        for i, word in enumerate(words):
            if word in FIND_EXEC:
                check_segment(words[i + 1:], [], state, verdicts, depth)
    elif tool == 'git':
        check_git(words, state, verdicts, from_stdin)
    elif tool == 'kubectl':
        check_kubectl(words, verdicts)
    elif tool == 'security':
        check_keychain(words, verdicts)
    elif tool == 'helm':
        i = first_word(words[1:], HELM_OPTS_WITH_VALUE)
        sub = '' if i is None else words[1 + i]
        if sub in HELM_MUTATING:
            verdicts.append(('ask', f'`helm {sub}` changes the live cluster outside ArgoCD; confirm it.'))
    elif tool == 'vault':
        check_nested(words, VAULT_MUTATING, VAULT_OPTS_WITH_VALUE, 'vault', verdicts)
    elif tool == 'argocd':
        check_nested(words, ARGOCD_MUTATING, ARGOCD_OPTS_WITH_VALUE, 'argocd', verdicts)
    elif tool not in NOT_WRAPPERS:  # perhaps a wrapper that WRAPPERS does not list
        for i, word in enumerate(words[1:], 1):
            if os.path.basename(word) == 'kubectl':
                check_kubectl(words[i:], verdicts)
                break


def reads_script_from_stdin(line):
    """True when a command on this line is a shell that runs its input, as in `bash <<EOF`."""
    for words, _ in segments(line):
        words, _ = strip_prefixes(words)
        if words and os.path.basename(words[0]) in SHELLS and shell_script(words) is None:
            return True
    return False


def evaluate_parsed(parsed, state, verdicts, depth):
    for nested in parsed.nested:
        evaluate_parsed(nested, state, verdicts, depth)
    for words, strings in segments(parsed.text):
        check_segment(words, strings, state, verdicts, depth)
    for line, body in parsed.heredocs:
        if reads_script_from_stdin(line):
            evaluate(body, state, verdicts, depth + 1)


def evaluate(command, state, verdicts, depth=0):
    if depth > MAX_DEPTH:
        verdicts.append(('ask', 'this command is nested too deeply to check; confirm it.'))
        return
    try:
        evaluate_parsed(Reader(command).script(), state, verdicts, depth)
    except ValueError:
        if re.search(r'\bgit\b.*\bpush\b', command, re.S):
            verdicts.append(('ask', 'could not parse this command, and it looks like a git push; '
                                    'confirm it.'))
        elif LIVE_CHANGE.search(command):  # the shell runs the lines before its syntax error
            verdicts.append(('ask', 'could not parse this command, and it looks like a live change; '
                                    'confirm it.'))


def decide(command, cwd):
    """(decision, reason) or None. deny beats ask."""
    verdicts = []
    evaluate(command, State(cwd), verdicts)
    for level in ('deny', 'ask'):
        reasons = [reason for decision, reason in verdicts if decision == level]
        if reasons:
            return level, ' '.join(dict.fromkeys(reasons))
    return None


def main():
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        return 0
    if payload.get('tool_name') != 'Bash':
        return 0
    command = (payload.get('tool_input') or {}).get('command') or ''
    cwd = payload.get('cwd') or os.getcwd()
    try:
        result = decide(command, cwd)
    except Exception as error:  # a crash would let the command through without a word
        result = ('ask', f'the guard failed on this command ({type(error).__name__}); confirm it.')
    if result:
        decision, reason = result
        json.dump({'hookSpecificOutput': {'hookEventName': 'PreToolUse',
                                          'permissionDecision': decision,
                                          'permissionDecisionReason': f'[guard_bash] {reason}'}},
                  sys.stdout)
    return 0


if __name__ == '__main__':
    sys.exit(main())
