const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const js=fs.readFileSync('Steppe_Demo.html','utf8').split('<script>')[1].split('</script>')[0];
const fields={}, picker={}, input={value:'Keep me'}, label={textContent:'Новый проект'};
const env={assert,console,location:{},setInterval(){},clearInterval(){},localStorage:{getItem(){return 'ru'},setItem(){}},
document:{documentElement:{},addEventListener(){},getElementById:k=>k==='uiLanguage'?picker:null,
querySelectorAll:q=>q.startsWith('aside')?[label]:[input],querySelector:q=>fields[q]??={}},input,label};
env.window=env;env.setTimeoutTest=setImmediate;
vm.runInNewContext(js+'\n'+`
setTimeoutTest(async()=>{
  assert.equal(P.name,sample.name);
  for(const lang of ['en','kk','ru']){
    picker.value=lang; picker.onchange();
    assert.equal(label.textContent,{ru:'Новый проект',en:'New project',kk:'Жаңа жоба'}[lang]);
    assert.equal(input.value,'Keep me');
    for(const [key,title] of STAGES){
      view=key; render();
      assert.ok($('#main').innerHTML.includes(title));
      assert.ok($('#panel').innerHTML.includes('<h2>'));
    }
  }
  console.log('21 stage renders passed');
});`,env);
