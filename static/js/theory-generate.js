// The same explicit generation form is used from the course and document editor.
function theoryDialog() {
  let dialog=document.querySelector('#theory-generate-dialog');
  if(dialog)return dialog;
  dialog=document.createElement('dialog');dialog.id='theory-generate-dialog';
  dialog.innerHTML='<form id="theory-generate-form"><h2>Создать теоретический материал</h2>'+
    '<p id="theory-lecture-name"></p><label>Модель ИИ<select id="theory-model" required></select></label>'+
    '<p id="theory-no-model" hidden>Подключите модель в <a href="/settings/models">настройках ИИ-моделей</a>.</p>'+
    '<label>Системный промпт<textarea id="theory-prompt" rows="10" maxlength="16000" required></textarea></label>'+
    '<p id="theory-generate-error" class="form-error" role="alert"></p><div class="dialog-actions">'+
    '<button type="button" class="btn" id="theory-generate-close">Отмена</button>'+
    '<button class="btn primary" id="theory-generate-submit">Создать материал</button></div></form>';
  document.body.append(dialog);return dialog;
}
async function openTheoryGenerator(lecture, metadata={}) {
  const dialog=theoryDialog(), q=s=>dialog.querySelector(s);
  const select=q('#theory-model'), submit=q('#theory-generate-submit'), error=q('#theory-generate-error');
  q('#theory-lecture-name').textContent=lecture.number+' · '+lecture.title;
  select.replaceChildren();submit.disabled=true;error.textContent='';
  q('#theory-no-model').hidden=true;
  q('#theory-prompt').value=metadata.prompt||'';
  let promptTouched=false;
  q('#theory-prompt').oninput=()=>{promptTouched=true;};
  q('#theory-generate-close').onclick=()=>dialog.close();
  let sending=false;
  dialog.oncancel=e=>{if(sending)e.preventDefault();};
  q('form').onsubmit=async e=>{
    e.preventDefault();if(sending||!select.value)return;
    sending=true;submit.disabled=true;error.textContent='';
    try {
      const result=await api('/api/theory/'+lecture.id+'/generate',{
        connection:select.value,prompt:q('#theory-prompt').value});
      location.href='/theory?id='+lecture.id+'&job='+result.id;
    }catch(err){error.textContent=err.message;sending=false;submit.disabled=false;}
  };
  if(!dialog.open)dialog.showModal();
  try {
    const config=await api('/api/theory/config');
    if(!metadata.prompt&&!promptTouched)q('#theory-prompt').value=config.defaultPrompt;
    const models=config.models.filter(m=>m.key_configured&&['found','unavailable'].includes(m.status));
    for(const model of models){
      const option=document.createElement('option');option.value=model.id;
      option.textContent=model.label+' · '+model.model;select.append(option);
    }
    if(models.some(m=>m.id===metadata.connection))select.value=metadata.connection;
    q('#theory-no-model').hidden=!!models.length;submit.disabled=!models.length;
  }catch(err){error.textContent=err.message;}
}
