let models=[], editingModel=null, deletingModel=null, busy=false;
const mq=s=>document.querySelector(s);
const statusNames={found:'Модель найдена',missing:'Модель не найдена',unavailable:'Проверка недоступна',error:'Ошибка подключения',key_missing:'Введите ключ снова'};
function usageCell(model,field) {
  const usage=model.usage||{}, n=usage[field];
  if(usage.unknown)return (n===null||n===undefined?'':Number(n).toLocaleString('ru-RU')+' · ')+'Провайдер не передал данные';
  return Number(n||0).toLocaleString('ru-RU');
}
function renderModels(){
  mq('#models-empty').hidden=!!models.length;
  mq('#model-rows').innerHTML=models.map(m=>'<tr><td>'+esc(m.label)+'<small>'+esc(m.base)+'</small></td>'+
    '<td>'+esc(m.model)+'</td><td>'+esc(usageCell(m,'input'))+'</td><td>'+esc(usageCell(m,'output'))+'</td>'+
    '<td><strong class="status-'+esc(m.status)+'">'+esc(statusNames[m.status]||m.detail)+'</strong><small>'+
      esc(m.detail)+' · '+(m.generated?'Генерация подтверждена':'Генерация не подтверждена')+'</small>'+
      (m.credential_mode==='session'&&m.key_configured?'<small>Ключ в памяти до перезапуска</small>':'')+
      (m.key_configured?'<small>Ключ настроен</small>':'')+'</td>'+
    '<td><details class="row-menu"><summary class="btn icon-btn" aria-label="Действия">⋯</summary><div class="popover">'+
    '<button data-recheck="'+m.id+'">Проверить подключение</button>'+
    '<button data-edit="'+m.id+'">Редактировать</button><button class="danger" data-delete="'+m.id+'">Удалить</button></div></details></td></tr>').join('');
}
async function loadModels(){
  try{models=(await api('/api/models')).models;renderModels();}catch(e){toast(e.message);}
}
function editModel(model){
  editingModel=model||null;
  mq('#model-dialog-title').textContent=model?'Редактировать подключение':'Добавить подключение';
  mq('#model-label').value=model?.label||'';mq('#model-base').value=model?.base||'';
  mq('#model-name').value=model?.model||'';mq('#model-key').value='';
  mq('#model-type').value=model?.connection_type||'openai';
  mq('#model-scope').value=model?.scope||'GIGACHAT_API_PERS';
  updateType();
  mq('#model-error').textContent='';mq('#model-dialog').showModal();
}
function updateType(){
  const oauth=mq('#model-type').value==='gigachat_oauth';
  const changed=!!editingModel && mq('#model-type').value!==(editingModel.connection_type||'openai');
  mq('#model-base-field').hidden=oauth;mq('#model-base').required=!oauth;
  mq('#model-scope-field').hidden=!oauth;
  if(oauth)mq('#model-base').value='https://api.giga.chat/v1';
  mq('#model-key-label').textContent=oauth?'Ключ авторизации GigaChat':'API-ключ';
  mq('#model-key').required=!editingModel||changed||!editingModel.key_configured;
  mq('#model-key').placeholder=mq('#model-key').required?'Введите ключ':'Оставьте пустым для сохранения ключа';
  mq('#key-hint').textContent=changed?'При смене типа введите секрет заново.':editingModel?.key_configured?'Ключ настроен. При смене адреса API введите новый ключ.':'Ключ хранится в учётных данных Windows или до перезапуска сервера.';
}
mq('#model-type').onchange=()=>{
  mq('#model-key').value='';
  if(mq('#model-type').value==='openai')mq('#model-base').value=editingModel?.connection_type==='gigachat_oauth'?'':(editingModel?.base||'');
  if(mq('#model-type').value==='gigachat_oauth'&&!mq('#model-name').value)mq('#model-name').value='GigaChat-2-Pro';
  updateType();
};
mq('#model-add').onclick=()=>editModel(null);
mq('#model-close').onclick=()=>{if(!busy){mq('#model-key').value='';mq('#model-dialog').close();}};
mq('#model-dialog').oncancel=e=>{if(busy)e.preventDefault();else mq('#model-key').value='';};
mq('#model-form').onsubmit=async e=>{
  e.preventDefault();if(busy)return;
  busy=true;mq('#model-save').disabled=true;mq('#model-save').textContent='Проверяем…';mq('#model-error').textContent='';
  try{
    const result=await api('/api/models/save',{id:editingModel?.id,label:mq('#model-label').value,
      base:mq('#model-base').value,key:mq('#model-key').value,model:mq('#model-name').value,
      connection_type:mq('#model-type').value,scope:mq('#model-scope').value});
    models=result.models;renderModels();mq('#model-key').value='';mq('#model-dialog').close();toast('Подключение сохранено');
  }catch(err){mq('#model-error').textContent=err.message;}
  finally{busy=false;mq('#model-save').disabled=false;mq('#model-save').textContent='Сохранить и проверить';}
};
mq('#model-rows').onclick=async e=>{
  const edit=e.target.closest('[data-edit]'), del=e.target.closest('[data-delete]'), check=e.target.closest('[data-recheck]');
  if(check){
    check.closest('details').open=false;check.disabled=true;
    toast('Проверяем подключение…');
    try{models=(await api('/api/models/recheck',{id:check.dataset.recheck})).models;renderModels();toast('Проверка завершена');}
    catch(err){toast(err.message);check.disabled=false;}
    return;
  }
  if(edit)editModel(models.find(m=>m.id===edit.dataset.edit));
  if(del){deletingModel=models.find(m=>m.id===del.dataset.delete);mq('#model-delete-label').textContent=deletingModel.label;mq('#model-delete-dialog').showModal();}
};
mq('#model-delete-cancel').onclick=()=>mq('#model-delete-dialog').close();
mq('#model-delete-form').onsubmit=async e=>{
  e.preventDefault();if(!deletingModel)return;
  try{await api('/api/models/delete',{id:deletingModel.id});mq('#model-delete-dialog').close();await loadModels();}
  catch(err){toast(err.message);}
};
loadModels();
