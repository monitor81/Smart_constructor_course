// The Markdown file is the only saved copy. Keep edits in memory until save succeeds.
const mapRoot=document.querySelector('#course-editor');
const mapEdit=document.querySelector('#course-edit');
const mapSave=document.querySelector('#course-save');
const mapCancel=document.querySelector('#course-cancel');
const mapStatus=document.querySelector('#course-edit-status');
let mapState=null, mapBusy=false, mapSequence=0;
const mapKey=()=>String(++mapSequence);
const mapOpen=new Set();
function mapMessage(text,error=false){
  mapStatus.textContent=text;mapStatus.classList.toggle('error',error);
}
function mapDirty(){return !!mapState && JSON.stringify(mapState.map)!==mapState.initial;}
function mapRemember(){
  mapOpen.clear();
  mapRoot.querySelectorAll('details.map-card[open]').forEach(d=>mapOpen.add(d.dataset.key));
}
function mapDetails(key,cls,summary,content){
  return '<details class="map-card '+cls+'" data-key="'+esc(key)+'" '+(mapOpen.has(key)?'open':'')+'><summary>'+summary+'</summary><div class="map-content">'+content+'</div></details>';
}
function mapButton(action,label,disabled=false,extra=''){
  return '<button type="button" class="btn compact '+(action.startsWith('delete')?'map-danger':'')+'" data-map-action="'+action+'" '+(disabled?'disabled':'')+' '+extra+'>'+esc(label)+'</button>';
}
function mapMenu(content){
  return '<details class="map-menu"><summary class="btn compact">Действия ···</summary><div class="map-menu-items">'+content+'</div></details>';
}
function mapInput(label,prop,value,type='text'){
  return '<label>'+esc(label)+'<input type="'+type+'" data-map-prop="'+prop+'" value="'+esc(value)+'" '+(type==='number'?'min="1" max="1440"':'maxlength="500"')+'></label>';
}
function mapSection(s){
  const required=mapState.required.includes(s.title);
  const body=(required?'<p class="map-hint">Обязательный раздел</p>':mapInput('Название раздела','sectionTitle',s.title)+
    '<div class="map-tools">'+mapMenu(mapButton('deleteSection','Удалить раздел'))+'</div>')+
    '<label>Текст раздела в Markdown</label><textarea data-map-prop="markdown" rows="10" aria-label="'+esc(s.title)+'">'+esc(s.markdown)+'</textarea>';
  return mapDetails('s'+s._key,'map-section',esc(s.title)+(required?'':' <span class="map-hint">· дополнительный</span>'),body);
}
function mapLecture(l,ti,li){
  const topic=mapState.map.topics[ti], other=mapState.map.topics.filter(t=>t!==topic);
  const move=other.length?'<label>Переместить в тему<select data-map-destination>'+other.map(t=>'<option value="'+esc(t.number)+'">'+esc(t.number+'. '+t.title)+'</option>').join('')+'</select></label>'+mapButton('moveTopic','Переместить'):'';
  const menu=mapMenu(mapButton('lectureUp','Выше',li===0)+mapButton('lectureDown','Ниже',li===topic.lectures.length-1)+move+mapButton('deleteLecture','Удалить лекцию'));
  const content=mapInput('Название лекции','lectureTitle',l.title)+mapInput('Продолжительность, мин','minutes',l.minutes,'number')+
    '<div class="map-tools">'+menu+'</div>'+l.sections.map(mapSection).join('')+
    '<div class="map-add">'+mapButton('addSection','Добавить раздел')+'</div>';
  return '<div class="map-lecture" data-li="'+li+'">'+mapDetails('l'+l.id,'map-lecture-card','<span class="map-lecture-summary">'+esc(l.id.replace('_','.')+' · '+l.title)+'</span>',content)+'</div>';
}
function mapTopic(t,ti){
  const content=mapInput('Название темы','topicTitle',t.title)+
    '<div class="map-tools">'+mapMenu(mapButton('topicUp','Выше',ti===0)+mapButton('topicDown','Ниже',ti===mapState.map.topics.length-1)+mapButton('deleteTopic','Удалить тему'))+'</div>'+
    t.lectures.map((l,li)=>mapLecture(l,ti,li)).join('')+'<div class="map-add">'+mapButton('addLecture','Добавить лекцию')+'</div>';
  return '<div class="map-topic" data-ti="'+ti+'">'+mapDetails('t'+t.number,'map-topic','<span class="map-topic-summary">'+esc('Тема '+t.number+'. '+t.title)+'</span>',content)+'</div>';
}
function mapRender(){
  const metadata=mapState.map.metadata.map((m,i)=>'<label>'+esc(m.title)+'<input type="text" maxlength="5000" data-map-prop="metadata" data-map-index="'+i+'" value="'+esc(m.value)+'"></label>').join('');
  const notes=mapState.map.notes.map((n,i)=>mapDetails('note'+i,'map-section',esc(n.title),
    '<label>Текст в Markdown</label><textarea rows="6" data-map-prop="note" data-map-index="'+i+'">'+esc(n.markdown)+'</textarea>')).join('');
  mapRoot.innerHTML=mapInput('Название курса','courseTitle',mapState.map.title)+
    '<p class="map-hint">Раскройте тему, лекцию и нужный раздел. Текст поддерживает Markdown, таблицы и LaTeX.</p>'+
    (metadata?mapDetails('metadata','','Сведения о карте',metadata):'')+
    mapState.map.topics.map(mapTopic).join('')+'<div class="map-add">'+mapButton('addTopic','Добавить тему')+'</div>'+notes;
}
function mapMode(editing){
  mapEdit.hidden=editing;
  document.querySelector('#course-edit-actions').hidden=!editing;
  mapRoot.hidden=!editing;
  document.querySelector('#course-meta').hidden=editing;
  document.querySelector('.course-sheet').hidden=editing;
}
mapEdit.addEventListener('click',async()=>{
  if(mapBusy)return;
  mapBusy=true;mapEdit.disabled=true;mapMessage('Загрузка карты…');
  try{
    const result=await api('/api/course-map');
    result.map.topics.forEach(t=>t.lectures.forEach(l=>l.sections.forEach(s=>s._key=mapKey())));
    mapState={...result,initial:JSON.stringify(result.map)};
    mapOpen.clear();mapRender();mapMode(true);mapMessage('');
  }catch(e){mapMessage(e.message,true);}
  finally{mapBusy=false;mapEdit.disabled=false;}
});
mapRoot.addEventListener('input',e=>{
  if(!mapState)return;
  const input=e.target, prop=input.dataset.mapProp;if(!prop)return;
  const topicEl=input.closest('.map-topic[data-ti]'), lectureEl=input.closest('.map-lecture');
  const topic=topicEl?mapState.map.topics[Number(topicEl.dataset.ti)]:null;
  const lecture=lectureEl?topic.lectures[Number(lectureEl.dataset.li)]:null;
  const sectionEl=input.closest('details.map-section');
  const section=sectionEl?lecture.sections.find(s=>'s'+s._key===sectionEl.dataset.key):null;
  if(prop==='courseTitle')mapState.map.title=input.value;
  if(prop==='metadata')mapState.map.metadata[Number(input.dataset.mapIndex)].value=input.value;
  if(prop==='note')mapState.map.notes[Number(input.dataset.mapIndex)].markdown=input.value;
  if(prop==='topicTitle'){
    topic.title=input.value;topicEl.querySelector('.map-topic-summary').textContent='Тема '+topic.number+'. '+topic.title;
  }
  if(prop==='lectureTitle'){
    lecture.title=input.value;lectureEl.querySelector('.map-lecture-summary').textContent=lecture.id.replace('_','.')+' · '+lecture.title;
  }
  if(prop==='minutes')lecture.minutes=input.value===''?null:Number(input.value);
  if(prop==='markdown')section.markdown=input.value;
  if(prop==='sectionTitle'){
    section.title=input.value;sectionEl.querySelector(':scope > summary').textContent=section.title;
  }
});
function mapAllocateTopic(){
  const used=new Set([...mapState.reserved.topics,...mapState.reserved.lectures.map(x=>x.split('_')[0])]);
  let n=1;while(used.has(String(n)))n++;
  mapState.reserved.topics.push(String(n));return String(n);
}
function mapAllocateLecture(topic){
  const used=new Set(mapState.reserved.lectures);
  let n=1;while(used.has(topic.number+'_'+n))n++;
  const id=topic.number+'_'+n;mapState.reserved.lectures.push(id);return id;
}
function mapSwap(items,index,delta){
  const next=index+delta;if(next<0||next>=items.length)return;
  [items[index],items[next]]=[items[next],items[index]];
}
mapRoot.addEventListener('click',e=>{
  const button=e.target.closest('[data-map-action]');if(!button||!mapState||mapBusy)return;
  const action=button.dataset.mapAction, topicEl=button.closest('.map-topic[data-ti]'), lectureEl=button.closest('.map-lecture');
  const ti=topicEl?Number(topicEl.dataset.ti):-1, li=lectureEl?Number(lectureEl.dataset.li):-1;
  const topics=mapState.map.topics, topic=topics[ti], lecture=topic?.lectures[li];
  const sectionEl=button.closest('details.map-section');
  mapRemember();
  if(action==='topicUp'||action==='topicDown')mapSwap(topics,ti,action==='topicUp'?-1:1);
  else if(action==='lectureUp'||action==='lectureDown')mapSwap(topic.lectures,li,action==='lectureUp'?-1:1);
  else if(action==='moveTopic'){
    const dest=button.closest('.map-menu').querySelector('[data-map-destination]').value;
    const target=topics.find(t=>t.number===dest);
    if(target&&target!==topic){topic.lectures.splice(li,1);target.lectures.push(lecture);mapOpen.add('t'+dest);}
  }else if(action==='deleteTopic'){
    const names=topic.lectures.map(l=>l.id.replace('_','.')+' · '+l.title).join('\n')||'Лекций нет';
    if(!window.confirm('Удалить тему из карты? Будут удалены строки лекций\n'+names+'\nСозданные материалы останутся в проекте.'))return;
    topics.splice(ti,1);
  }else if(action==='deleteLecture'){
    if(!window.confirm('Удалить лекцию '+lecture.id.replace('_','.')+' из карты? Созданные материалы останутся в проекте.'))return;
    topic.lectures.splice(li,1);
  }else if(action==='addTopic'){
    const number=mapAllocateTopic();topics.push({number,title:'Новая тема',lectures:[]});mapOpen.add('t'+number);
  }else if(action==='addLecture'){
    const id=mapAllocateLecture(topic);
    topic.lectures.push({id,title:'Новая лекция',minutes:20,sections:mapState.required.map(title=>({index:null,title,markdown:'',_key:mapKey()}))});
    mapOpen.add('t'+topic.number);mapOpen.add('l'+id);
  }else if(action==='addSection'){
    let title='Новый раздел',n=2;while(lecture.sections.some(s=>s.title===title))title='Новый раздел '+n++;
    const key=mapKey();lecture.sections.push({index:null,title,markdown:'',_key:key});mapOpen.add('s'+key);
  }else if(action==='deleteSection'){
    lecture.sections=lecture.sections.filter(s=>'s'+s._key!==sectionEl.dataset.key);
  }
  mapRender();
});
mapCancel.addEventListener('click',()=>{
  if(mapBusy)return;
  if(mapDirty()&&!window.confirm('Отменить несохранённые изменения карты?'))return;
  mapState=null;mapRoot.innerHTML='';mapMode(false);mapMessage('');
});
mapSave.addEventListener('click',async()=>{
  if(!mapState||mapBusy)return;
  mapBusy=true;mapSave.disabled=mapCancel.disabled=true;mapRoot.inert=true;mapMessage('Сохранение карты…');
  try{
    await api('/api/course-map',{revision:mapState.revision,map:mapState.map});
    await load();
    mapState=null;mapRoot.innerHTML='';mapMode(false);mapMessage('Карта сохранена');
  }catch(e){mapMessage(e.message,true);}
  finally{mapBusy=false;mapSave.disabled=mapCancel.disabled=false;mapRoot.inert=false;}
});
window.addEventListener('beforeunload',e=>{if(mapDirty()){e.preventDefault();e.returnValue='';}});
