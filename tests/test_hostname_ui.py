"""Real Chromium form verification with a mocked build endpoint; no image build."""
import html
import json
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

from tests.test_builder_ui import BROWSER, ROOT


@unittest.skipUnless(BROWSER, "A Chromium browser is required")
class HostnameUITests(unittest.TestCase):
    def test_hostname_keyboard_validation_language_payload_and_narrow_layout(self):
        fixture = r"""<script>
window.setTimeout=()=>0;
window.calls=[];
window.fetch=async(url,options)=>{
  if(options) calls.push(JSON.parse(options.body));
  return {ok:true,json:async()=>url==='/api/setup'
    ? {token:'fixture',image:'fixture.img.xz',remote_enabled:false,base:{url:'https://example.invalid/'}}
    : {status:'idle',message:'Bereit'}};
};
</script>"""
        checks = r"""<script>
window.addEventListener('load',async()=>{
 const assert=(ok,text)=>{if(!ok)throw Error(text)};
 let result;
 try{
  await Promise.resolve(); await Promise.resolve();
  const field=document.querySelector('#hostname'), form=document.querySelector('#builder');
  assert(field.value==='kali-pi4','default');
  document.querySelector('label[for=hostname]').click();
  assert(document.activeElement===field,'label focus');
  document.querySelector('[name=name]').value='Phone';
  document.querySelector('[name=mac]').value='02:11:22:33:44:55';
  document.querySelector('[name=password]').value='11111111';
  for(const lang of ['de','en']){
   setLanguage(lang);
   for(const bad of ['', '-pi','pi-', 'pi.local','pi_name','Kali','a'.repeat(64)]){
    field.value=bad;
    const count=calls.length;
    await form.onsubmit({preventDefault(){}});
    assert(calls.length===count,'invalid submitted');
    assert(document.activeElement===field,'first error focus');
    assert(field.getAttribute('aria-invalid')==='true','invalid state');
    assert(field.getAttribute('aria-describedby')==='message','error association');
    assert(field.validationMessage.startsWith(lang==='de'?'Gerätename:':'Device name:'),'localized error');
   }
   field.value=' Field-Pi ';
   field.dispatchEvent(new Event('input',{bubbles:true}));
   assert(!field.hasAttribute('aria-describedby'),'error association after recovery');
   await form.onsubmit({preventDefault(){}});
   assert(calls.at(-1).hostname==='field-pi','normalized payload');
   assert(calls.at(-1).ssid==='Pi4','SSID altered');
   assert(field.disabled,'running state');
   display({status:'idle',message:'Bereit',percent:0});
   assert(!field.disabled && field.value===' Field-Pi ','recovery preserves input');
  }
  field.focus();
  const visible=field.getBoundingClientRect();
  assert(visible.width>100 && visible.right<=innerWidth,'field overflow');
  assert(document.documentElement.scrollWidth<=innerWidth,'page overflow');
  assert(!document.querySelector('#hostname-help'),'obsolete hint remains');
  result={passed:true,viewport:innerWidth,checks:['label focus','invalid focus','DE/EN','aria','normalized payload','SSID unchanged','running/recovery','narrow layout']};
 }catch(error){result={passed:false,error:String(error)}}
 const pre=document.createElement('pre');pre.id='hostname-test-result';pre.textContent=JSON.stringify(result);document.body.append(pre);
});
</script>"""
        source = (ROOT / "builder/ui.html").read_text(encoding="utf-8")
        source = source.replace("<script>", fixture + "<script>", 1).replace("</html>", checks + "</html>")
        for width in (1200, 390):
            with self.subTest(width=width), tempfile.TemporaryDirectory(prefix="pi4-hostname-ui-") as folder:
                folder = Path(folder)
                page = folder / "fixture.html"
                page.write_text(source, encoding="utf-8")
                run = subprocess.run([BROWSER, "--headless", "--disable-gpu", "--no-first-run",
                    "--disable-extensions", "--user-data-dir=" + str(folder / "profile"),
                    "--window-size=" + str(width) + ",1000", "--virtual-time-budget=2000",
                    "--dump-dom", page.as_uri()], capture_output=True, text=True, encoding="utf-8",
                    errors="replace", timeout=40)
                match = re.search(r'<pre id="hostname-test-result">(.*?)</pre>', run.stdout, re.S)
                self.assertIsNotNone(match, run.stderr[-1000:])
                result = json.loads(html.unescape(match.group(1)))
                self.assertTrue(result["passed"], result)
