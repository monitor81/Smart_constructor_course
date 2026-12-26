(() => {
  if (!editing) return;
  const $=s=>document.querySelector(s);
  const panel=$('#codex-dialog'), prompt=$('#codex-prompt'), saveDialog=$('#codex-save-dialog');
  const storageKey='studio-codex-prompt-'+id;
  let jobs=[], pending=null, submitting=false, polling=false, pollAgain=false, localError='', promptTouched=false, dismissed=new Set(), autoOpened=new Set(), watching=new Set();
  try {prompt.value=sessionStorage.getItem(storageKey)||'';} catch {}
  prompt.addEventListener('input',()=>{
    localError='';promptTouched=true;
    try {sessionStorage.setItem(storageKey,prompt.value);} catch {}
    updatePanel();
  });
  const endpoint=()=>'/api/decks/'+id+'/edit-jobs';
  const latest=()=>jobs.find(j=>j.state==='running'||j.state==='ready')||null;
  const drafts=()=>jobs.filter(j=>j.state==='ready'||j.state==='conflict');
  function updatePanel(){
    const active=latest(), last=jobs[0];
    $('#codex-context').textContent=($('#deck-title').textContent||'Презентация')+' · Слайд '+current;
    $('#codex-send').disabled=!!active||submitting||!prompt.value.trim()||!!window.codexDraft;
    $('#codex-open').disabled=submitting;
    $('#codex-indicator').hidden=!active;
    let message=localError||active?.message||((last?.state==='error')?last.message:'');
    $('#codex-status').textContent=message;
    $('#codex-status').className=localError||(last?.state==='error'&&!active)?'codex-error':'';
    const available=drafts()[0];
    $('#codex-open-draft').hidden=!available;
    $('#codex-open-draft').onclick=()=>requestDraft(available);
    const list=$('#codex-drafts'), all=drafts();
    list.hidden=all.length<2;list.replaceChildren();
    if(all.length>1)for(const job of all){
      const button=document.createElement('button');
      button.className='btn compact';
      button.textContent='Слайд '+job.slideNumber+' · '+new Date(job.created*1000).toLocaleString('ru-RU');
      button.onclick=()=>requestDraft(job);list.append(button);
    }
  }
  function openPanel(){
    updatePanel();
    if(!panel.open)panel.showModal();
    poll();
    prompt.focus();
  }
  $('#codex-open').onclick=openPanel;
  $('#codex-close').onclick=()=>panel.close();
  async function poll(){
    if(polling){pollAgain=true;return;}
    polling=true;
    try{
      const data=await api(endpoint());
      const previous=new Map(jobs.map(j=>[j.id,j.state]));
      jobs=data.jobs;updatePanel();
      if(!promptTouched&&!prompt.value&&jobs[0]?.state==='error'){
        prompt.value=jobs[0].prompt||'';
        try{sessionStorage.setItem(storageKey,prompt.value);}catch{}
        updatePanel();
      }
      for(const job of jobs){
        if(job.state==='running')watching.add(job.id);
        else watching.delete(job.id);
      }
      const ready=jobs.find(j=>j.state==='ready');
      if(ready&&!dismissed.has(ready.id)&&!autoOpened.has(ready.id)&&!window.codexDraft){
        if(!operations.length&&!saving&&slides.length){
          autoOpened.add(ready.id);
          await showDraft(ready);
        }else if(previous.get(ready.id)==='running'){
          toast('Черновик Codex готов. Откройте его из панели Codex.');
        }
      }
      const failed=jobs.find(j=>j.state==='error'&&previous.get(j.id)==='running');
      if(failed)toast(failed.message);
    }catch{} finally{polling=false;if(pollAgain){pollAgain=false;poll();}}
  }
  async function send(target, text){
    if(submitting)return;
    submitting=true;localError='';updatePanel();
    try{
      const result=await api(endpoint(),{revision,slide:target,prompt:text});
      watching.add(result.job.id);
      jobs=[result.job,...jobs.filter(j=>j.id!==result.job.id)];
      panel.close();toast('Задание отправлено в Codex');
    }catch(e){localError=e.message;if(!panel.open)panel.showModal();}
    finally{submitting=false;updatePanel();}
  }
  $('#codex-send').onclick=async()=>{
    const target=slides[current-1]?.id, text=prompt.value.trim();
    if(!target||!text||latest()||submitting)return;
    $('#codex-send').disabled=true;
    post('finish');await new Promise(r=>setTimeout(r,80));
    if(operations.length){
      pending={type:'send',target,text};
      panel.close();$('#codex-save-send').textContent='Сохранить и отправить';saveDialog.showModal();
    }else await send(target,text);
    updatePanel();
  };
  function requestDraft(job){
    if(!job)return;
    if(operations.length){
      pending={type:'preview',job};
      if(panel.open)panel.close();
      $('#codex-save-send').textContent='Сохранить и открыть';saveDialog.showModal();
    }else{if(panel.open)panel.close();showDraft(job);}
  }
  $('#codex-back-edit').onclick=()=>{pending=null;saveDialog.close();};
  saveDialog.addEventListener('cancel',()=>{pending=null;});
  $('#codex-save-send').onclick=async()=>{
    const action=pending;
    if(!action)return;
    $('#codex-save-send').disabled=true;
    const ok=await save();
    $('#codex-save-send').disabled=false;
    if(!ok){localError='Не удалось сохранить: '+lastSaveError;saveDialog.close();pending=null;openPanel();return;}
    saveDialog.close();pending=null;
    if(action.type==='send')await send(action.target,action.text);
    else await showDraft(action.job);
  };
  async function showDraft(job){
    try{
      if(operations.length||saving)return;
      const nextChannel=uuid();
      const data=await api('/api/edit-jobs/'+job.id+'/preview?channel='+nextChannel);
      if(panel.open)panel.close();
      window.codexDraft=job;
      $('#codex-apply').disabled=true;
      $('#codex-preview-bar').hidden=false;
      $('#codex-preview-message').textContent=job.state==='conflict'?job.message:
        data.sourceChanged?'Исходная версия изменилась. Новые ручные правки будут сохранены при безопасном применении.':'Просмотрите результат перед применением';
      $('#editor-tools').hidden=true;$('#properties').hidden=true;
      $('#save').hidden=true;$('#undo').hidden=true;$('#save-state').textContent='Предпросмотр';
      slides=data.slides;thumbs=new Map();current=Math.min(job.focus||1,slides.length);
      properties(null);navigation();channel=nextChannel;ready=false;frame.srcdoc=data.html;
    }catch(e){toast(e.message);}
  }
  async function returnToEditor(){
    const job=window.codexDraft;
    if(job)dismissed.add(job.id);
    try{
      const data=await api('/api/decks/'+id);
      revision=data.revision;slides=data.slides;thumbs=new Map();
      current=Math.min(current,slides.length)||1;
      const loaded=new Promise(resolve=>{
        const timer=setTimeout(resolve,10000);
        frame.addEventListener('load',()=>{clearTimeout(timer);resolve();},{once:true});
      });
      if(!await render(current))return;
      await loaded;
      window.codexDraft=null;
      $('#codex-preview-bar').hidden=true;$('#editor-tools').hidden=false;$('#properties').hidden=false;
      $('#save').hidden=false;$('#undo').hidden=false;
      state();updatePanel();
    }catch(e){toast(e.message);}
  }
  $('#codex-return').onclick=returnToEditor;
  $('#codex-cancel').onclick=async()=>{
    const job=window.codexDraft;if(!job)return;
    try{await api('/api/edit-jobs/'+job.id+'/cancel',{});await returnToEditor();toast('Черновик отменён');await poll();}
    catch(e){toast(e.message);}
  };
  $('#codex-apply').onclick=async()=>{
    const job=window.codexDraft;if(!job)return;
    $('#codex-apply').disabled=true;
    try{
      const result=await api('/api/edit-jobs/'+job.id+'/apply',{});
      if(result.conflict){
        job.state='conflict';job.message=result.message;
        $('#codex-preview-message').textContent=result.message;return;
      }
      current=result.focus||current;
      await returnToEditor();toast(result.rebased?'Изменения применены с сохранением ручных правок':'Изменения Codex применены');await poll();
    }catch(e){toast(e.message);}
    finally{$('#codex-apply').disabled=false;}
  };
  window.addEventListener('message',e=>{
    const m=e.data;
    if(!window.codexDraft||e.source!==frame.contentWindow||!m||m.channel!==channel||m.type!=='preview_health')return;
    $('#codex-apply').disabled=!m.ok;
    if(!m.ok)$('#codex-preview-message').textContent='Проверка черновика: '+m.problems.join('. ');
  });
  window.addEventListener('studio-editor-ready',poll);
  setInterval(()=>{if(watching.size||panel.open)poll();},3000);poll();
})();
