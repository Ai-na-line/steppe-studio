"""Build a standalone preview from the dashboard template. No API keys needed."""
from pathlib import Path

root = Path(__file__).resolve().parents[1]
html = (root / "templates/index.html").read_text(encoding="utf-8")
fixture = """
const sample = {
  id:"ab123456", name:"Silk Road · Жібек жолы", query:"Silk Road caravan routes",
  spent_usd:0, audio_langs:[], outputs:[], images:[], clips:[], log:["Demo · Offline"],
  status:Object.fromEntries(STAGES.map(([key],i)=>[key,{state:i<2?"done":"todo"}])),
  video:{title:"Caravan routes",url:"#"},
  summary:{topic:"Across the steppe",summary:"A caravan stops at a market on the Silk Road.",
    key_facts:[{fact:"Trade linked cities across Central Asia.",date_or_place:"Central Asia",confidence:"Demo"}],
    gaps:["Who guided the caravans?"]}
};
const settings={keys:{youtube:true,gemini:true,claude:true},voices:{en:"English",kk:"Қазақша"},
  labels:{summary:"Gemini",script:"Claude",review:"Claude",translate:"Claude"},image_model:"Gemini",image_usd:0.05};
window.fetch=async (url,opts={})=>{
  if(opts.method && opts.method!=="GET") throw new Error("Read-only demo");
  return {ok:true,json:async()=>({
    "/api/config":settings,"/api/projects":[sample],"/api/projects/ab123456":sample,"/api/music":{jobs:[]}
  }[url] || {})};
};
document.addEventListener("click",event=>{
  if(event.target.closest("button:not(.st):not(.mobile),a,input[type=file],.drop")){
    event.preventDefault();
    event.stopImmediatePropagation();
  }
},true);
location.hash="#p=ab123456";
init();
"""
assert html.count("\ninit();\n") == 1
html = html.replace("\ninit();\n", fixture).replace(
    "<head>", """<head><meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:">"""
).replace("<aside>",'<aside><p style="color:#ffb77e;font-size:10px;letter-spacing:2px;margin:0 6px 10px">DEMO · READ ONLY</p>')
Path("Steppe_Demo.html").write_text(html, encoding="utf-8")

