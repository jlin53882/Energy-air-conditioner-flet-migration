"""互動樣稿守門：把所有情境組合都畫一次，檢查畫面沒有互相矛盾。

由來：分離式空調樣稿在 6 輪審查中被提出 11 個問題，都是「某個情境組合沒看過」。
樣稿的矛盾會被照著實作，所以每次改樣稿都要全組合檢查，而不是只看改到的畫面。
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "docs" / "split_ac" / "ui_template" / "index.html"

HARNESS = r"""
const fs=require('fs');
const html=fs.readFileSync(process.argv[2],'utf8');
const code=html.slice(html.indexOf('<script>')+8,html.lastIndexOf('</script>'));
const main={innerHTML:''};
const document={querySelector:()=>main,addEventListener:()=>{}};
const bad=new Map();
const fail=(rule,ctx)=>{if(!bad.has(rule))bad.set(rule,ctx)};
const check=`
let count=0;
const text=h=>h.replace(/<[^>]*>/g,' ');
for(const tab of TABS.map(t=>t[0]))for(const state of STATES.map(s=>s[0]))for(const mode of ['single','multi'])
for(const run of ['cool','heat'])for(const met of ['outdoor','indoor'])for(const box of ['star','box'])
for(const input of ['te','p'])for(const ref of Object.keys(REFS))for(const br of [2,5,8]){
 if(mode==='single'&&(box!=='star'||input!=='te'||br!==2))continue;
 Object.assign(S,{tab,state,mode,run,met,box,input,ref,br});
 const ctx=JSON.stringify({tab,state,mode,run,met,box,input,ref,br});count++;
 try{render()}catch(e){fail('畫面不可出錯：'+e.message,ctx);continue}
 const h=main.innerHTML,t=text(h),letters='ABCDEFGH'.slice(0,S.br).split('');
 if(/undefined|NaN|\\[object/.test(t))fail('畫面出現 undefined／NaN：補上該情境的內容',ctx);
 if((state==='none'||state==='run')&&t.replace('XX 代表計算後才有的值','').includes('XX'))fail('尚無結果或計算中不可顯示 XX：數值一律用 X()，不要寫死',ctx);
 if(state==='flash'&&/COP<\\/span><span class="val num">XX/.test(h))fail('無解情境不可顯示 COP：COP 一律用 cop()',ctx);
 if(state==='flash'&&run==='heat'&&t.includes('EEV 可用壓差 ≤ 0'))fail('暖房細管是過冷液，失敗原因應為閃蒸',ctx);
 if(state==='legacy'&&(S.run!=='cool'||S.met!=='indoor'||S.mode!=='single'))fail('舊案例固定為一對一、冷房、室內節流：在 render() 統一',ctx);
 if(state!=='legacy'&&(S.run==='heat'||(S.mode==='multi'&&S.box==='box'))&&S.met!=='outdoor')fail('暖房與分歧盒的節流位置由系統型式決定：在 render() 統一',ctx);
 if(S.mode==='multi'){
  if(tab==='sys'&&!letters.every(b=>t.includes('室內機 '+b)))fail('支路清單要列出每一台室內機：由 S.br 產生',ctx);
  if((tab==='pipe'||tab==='ana')&&!letters.every(b=>new RegExp('class="chip"[^>]*>(支路 )?'+b+'<').test(h)))fail('支路切換要列出每一台室內機：由 S.br 產生',ctx);
  if(tab==='sys'&&t.includes('直接指定時')!==(S.input==='p'))fail('選「直接給壓力」時才顯示、也必須顯示壓力欄位',ctx);
 }
 if(/\\d\\s*g(?![\\/A-Za-z])/.test(text(oemCard())))fail('樣稿不可算出原廠追加量：接不到規則就放占位符，避免被當成充填建議',ctx);
}
globalThis.__count=count;`;
new Function('document','main','fail',code+check)(document,main,fail);
if(!(globalThis.__count>1000))fail('情境組合數過少，掃描迴圈可能失效',String(globalThis.__count));
for(const [r,c] of bad)console.log(r+'\n  第一個情境：'+c);
process.exit(bad.size?1:0);
"""


def _node() -> str:
    node = shutil.which("node")
    if node is None:
        if os.environ.get("CI"):
            pytest.fail("CI 需要 Node.js 才能檢查互動樣稿")
        pytest.skip("本機沒有 Node.js；CI 會執行")
    return node


def _run(template: Path, tmp_path: Path) -> subprocess.CompletedProcess[str]:
    harness = tmp_path / "harness.js"
    harness.write_text(HARNESS, encoding="utf-8")
    return subprocess.run([_node(), str(harness), str(template)], capture_output=True, text=True, encoding="utf-8",
                          timeout=120, check=False)


def test_every_scenario_is_consistent(tmp_path):
    result = _run(TEMPLATE, tmp_path)
    assert result.returncode == 0, "樣稿情境互相矛盾：\n" + result.stdout + result.stderr


@pytest.mark.parametrize("before, after, message", [
    ("'ABCDEFGH'.slice(0,S.br).split('').map((b,i)=>`<span class=\"chip\" aria-pressed=\"${!i}\">${b}</span>`)",
     "['A','B','C'].map((b,i)=>`<span class=\"chip\" aria-pressed=\"${!i}\">${b}</span>`)", "支路切換"),
    ("['追加量',S.state==='missing'?'無資料':X()]", "['追加量','75 g']", "追加量"),
    ("if(heat()||boxed())S.met='outdoor';", "", "節流位置"),
    ("heat()||S.met==='indoor'?'液管", "S.met==='indoor'?'液管", "閃蒸"),
    ("const cop=()=>S.state==='flash'?'無解':X();", "const cop=()=>X();", "COP"),
    ("if(S.state==='legacy')Object.assign(S,{run:'cool',met:'indoor',mode:'single'});", "", "舊案例"),
    ("${S.input==='p'?fld(", "${S.input==='never'?fld(", "壓力欄位"),
    ("const X=()=>S.state==='none'?'—':", "const X=()=>", "尚無結果"),
])
def test_guard_catches_known_mistakes(tmp_path, before, after, message):
    """把審查時真的發生過的錯誤放回去，守門必須擋下。"""
    html = TEMPLATE.read_text(encoding="utf-8")
    assert html.count(before) == 1, before
    broken = tmp_path / "broken.html"
    broken.write_text(html.replace(before, after), encoding="utf-8")
    result = _run(broken, tmp_path)
    assert result.returncode == 1 and message in result.stdout, result.stdout + result.stderr
