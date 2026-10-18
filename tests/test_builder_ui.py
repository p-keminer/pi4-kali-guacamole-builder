"""Exercise the real builder DOM in an available Chromium browser; no image build."""
import ast
import html
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent.parent
BROWSER = next((str(path) for path in (
    os.environ.get("PI4_TEST_BROWSER", ""),
    shutil.which("chromium") or "", shutil.which("google-chrome") or "",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
) if path and Path(path).is_file()), None)


def visible_backend_messages():
    """Representative values of the actual validation/progress message contract."""
    def examples(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return [node.value]
        if isinstance(node, ast.IfExp):
            return examples(node.body) + examples(node.orelse)
        if isinstance(node, ast.JoinedStr):
            return ["".join(part.value if isinstance(part, ast.Constant) else "1" for part in node.values)]
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            left = ["Steuergerät 1: "] if isinstance(node.left, ast.Name) and node.left.id == "prefix" else examples(node.left)
            return [a + b for a in left for b in examples(node.right) or ["diagnostic"]]
        return []

    messages = set()
    for source in (ROOT / "builder").glob("*.py"):
        for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call) and node.exc.args:
                messages.update(examples(node.exc.args[0]))
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "progress" and len(node.args) > 1:
                messages.update(examples(node.args[1]))
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "hash_file" and len(node.args) > 2:
                messages.update(examples(node.args[2]))
    return sorted(messages)


@unittest.skipUnless(BROWSER, "A Chromium browser is required")
class BuilderLanguageTests(unittest.TestCase):
    def test_language_change_preserves_form_and_status_and_survives_reload(self):
        source = (ROOT / "builder/ui.html").read_text(encoding="utf-8")
        fixture = """<script>
window.setTimeout = () => 0;
window.fixtureRequests = [];
window.fetch = async (url, options) => {
  if (options) window.fixtureRequests.push({url, payload: JSON.parse(options.body)});
  const data = url === '/api/setup' ? {token:'fixture', image:'fixture.img.xz', remote_enabled:true, base:{url:'https://example.invalid/image'}}
    : url === '/api/status' ? {status:'idle',message:'Bereit'} : url === '/api/browse' ? {path:'selected.img.xz'} : {ok:true};
  return {ok:true, json:async () => data};
};
</script>"""
        checks = r"""<script>
window.addEventListener('load', async () => {
  let result;
  const assert = (condition, message) => { if (!condition) throw Error(message); };
  const snapshot = () => [...document.querySelectorAll('#builder input')].map(el =>
    [el.id, el.name, el.value, el.checked, el.type, el.disabled]);
  try {
    await Promise.resolve(); await Promise.resolve();
    if (localStorage.getItem('fixture-reload') === 'yes') {
      assert(document.documentElement.lang === 'en', 'Language lost on reload');
      assert(document.querySelector('#build').textContent === 'Build image', 'Reload labels not translated');
      assert(document.querySelector('#guacamole-password').value === 'change-me-before-use', 'Guacamole default changed');
      assert(!document.querySelector('#direct-ssh').checked, 'SSH no longer defaults off');
      result = {passed:true, checks:['labels','form values','switch','password visibility','dynamic devices','keyboard layout','progress','errors','validation','picker language','reload','backend messages']};
    } else {
      assert(!document.querySelector('#remote-username'), 'Internal username must not be a field');
      const first = document.querySelector('.device');
      document.querySelector('#ssid').value = 'Test network';
      document.querySelector('#packages').value = 'fixture/packages';
      first.querySelector('[name=name]').value = 'My phone';
      first.querySelector('[name=mac]').value = '02:11:22:33:44:55';
      first.querySelector('[name=password]').value = 'WiFi1234';
      document.querySelector('#guacamole-password').value = 'Different-web-password';
      document.querySelector('#direct-ssh').checked = true;
      document.querySelector('#reveal-guacamole').click();
      const before = JSON.stringify(snapshot());
      document.querySelector('[data-language=en]').click();
      assert(JSON.stringify(snapshot()) === before, 'Language switch altered inputs or their states');
      assert(first === document.querySelector('.device'), 'Device DOM replaced');
      assert(document.querySelector('#build').textContent === 'Build image', 'Button label not translated');
      assert(document.querySelector('#reveal-guacamole').getAttribute('aria-label') === 'Hide Guacamole password', 'Eye state lost');
      document.querySelector('#add').click();
      assert(document.querySelector('#devices').lastElementChild.querySelector('[data-i18n]').textContent === 'Name', 'New device language wrong');
      document.querySelector('#remove').click();
      assert(JSON.stringify(snapshot()) === before, 'Adding/removing device altered original inputs');
      await document.querySelector('#browse').onclick();
      assert(window.fixtureRequests.at(-1).payload.language === 'en', 'Picker language missing');
      const name = first.querySelector('[name=name]');
      name.value = ''; name.checkValidity();
      assert(name.validationMessage === 'Fill in this field.', 'Required-field validation not translated');
      document.querySelector('[data-language=de]').click();
      assert(name.validationMessage === 'Dieses Feld ausfüllen.', 'Validation did not switch back');
      name.value = 'My phone'; name.dispatchEvent(new Event('input', {bubbles:true}));
      for (const [selectedLanguage, layout] of [['de','de'],['en','us']]) {
        document.querySelector(`[data-language=${selectedLanguage}]`).click();
        await document.querySelector('#builder').onsubmit({preventDefault(){}});
        assert(window.fixtureRequests.at(-1).payload.keyboard_layout === layout, 'Image keyboard does not match active language');
        display({status:'idle',percent:0,message:'Bereit'});
      }
      const status = document.querySelector('#status');
      display({status:'running',percent:68,message:'Desktop und Shell einrichten',operation:'image'});
      const runningBefore = JSON.stringify(snapshot());
      document.querySelector('[data-language=en]').click();
      assert(document.querySelector('#message').textContent === 'Setting up desktop and shell', 'Progress message not translated');
      assert(document.querySelector('#progress').value === 68 && !document.querySelector('#spinner').hidden, 'Progress state changed');
      assert(JSON.stringify(snapshot()) === runningBefore && status === document.querySelector('#status'), 'Running state changed');
      display({status:'failed',percent:68,message:'Steuergerät 2: diese WLAN-MAC wurde bereits eingetragen.'});
      assert(document.querySelector('#message').textContent === 'Control device 2: this Wi-Fi MAC has already been entered.', 'Dynamic error not translated');
      document.querySelector('[data-language=de]').click();
      assert(document.querySelector('#message').textContent.startsWith('Steuergerät 2:'), 'Original error lost');
      document.querySelector('[data-language=en]').click();
      for (const message of window.backendMessages) assert(translate(message) !== message, 'Missing message translation: ' + message);
      localStorage.setItem('fixture-reload', 'yes');
      location.reload();
      return;
    }
  } catch (error) { result = {passed:false,error:String(error),stack:error.stack}; }
  const output = document.createElement('pre'); output.id = 'test-result'; output.textContent = JSON.stringify(result); document.body.append(output);
});
</script>"""
        source = source.replace("<script>", fixture + "<script>", 1)
        source = source.replace("</html>", "<script>window.backendMessages=" + json.dumps(visible_backend_messages()) + ";</script>" + checks + "</html>")
        with tempfile.TemporaryDirectory(prefix="pi4-ui-test-") as temporary:
            folder = Path(temporary)
            page = folder / "fixture.html"
            page.write_text(source, encoding="utf-8")
            run = subprocess.run([BROWSER, "--headless", "--disable-gpu", "--no-first-run",
                "--disable-extensions", "--user-data-dir=" + str(folder / "profile"),
                "--virtual-time-budget=2000", "--dump-dom", page.as_uri()],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=40)
            match = re.search(r'<pre id="test-result">(.*?)</pre>', run.stdout, re.S)
            self.assertIsNotNone(match, "Browser did not return test results: " + run.stderr[-1000:])
            result = json.loads(html.unescape(match.group(1)))
            self.assertTrue(result["passed"], result)


if __name__ == "__main__":
    unittest.main()
