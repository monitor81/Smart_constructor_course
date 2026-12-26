let course, opened=new Set(), menu=null, pending=null;
const rows=document.querySelector('#lecture-rows');
const dialog=document.querySelector('#action-dialog');
const groups=[
  ['Цель и результаты обучения',/^(Цель лекции|Ожидаемые результаты)$/],
  ['Понятия',/понятия|Глубина раскрытия/i],
  ['Содержание лекции',/^Содержание и объяснения$/],
  ['Сценарий и хронометраж',/сценарий/i],
  ['Демонстрации',/Демонстрации и интерактивные точки/i],
  ['Источники',/^Источники$/]
];
function detail(lecture) {
  const used=new Set();
  let html='';
  for(const [title,match] of groups) {
    const sections=lecture.sections.filter(s=>!used.has(s)&&match.test(s.title));
    if(!sections.length)continue;
    sections.forEach(s=>used.add(s));
    html+='<section class="detail-section"><h3>'+esc(title)+'</h3>'+sections.map(s=>'<div class="field"><h4>'+esc(s.title)+'</h4>'+s.html+'</div>').join('')+'</section>';
  }
  const rest=lecture.sections.filter(s=>!used.has(s));
  if(rest.length)html+='<section class="detail-section"><h3>Дополнительная методическая информация</h3>'+rest.map(s=>'<div class="field"><h4>'+esc(s.title)+'</h4>'+s.html+'</div>').join('')+'</section>';
  return html;
}
function actionCell(l) {
  if(l.job?.state==='running')return '<span class="running" role="status"><i class="spinner"></i> '+esc(l.job.message||'Создаётся презентация…')+'</span>';
  const error=l.job?.state==='error'?'<p class="generation-error" role="alert">'+esc(l.job.message||'Не удалось создать презентацию')+'</p>':'';
  if(!l.exists)return '<button class="btn primary compact" data-action="generate" data-id="'+l.id+'">'+icon('plus')+' Создать презентацию</button>'+error;
  return '<div class="action-wrap"><a class="btn compact" href="/view?id='+l.id+'">'+icon('play')+' Открыть</a><button class="btn icon-btn compact" aria-label="Дополнительные действия" aria-expanded="'+(menu===l.id)+'" data-action="menu" data-id="'+l.id+'">'+icon('more')+'</button>'+
    (menu===l.id?'<div class="popover"><a href="/edit?id='+l.id+'">'+icon('edit')+' Редактировать</a><a href="/download/'+l.id+'">'+icon('download')+' Скачать</a><button data-action="regenerate" data-id="'+l.id+'">'+icon('refresh')+' Создать заново</button><button class="danger" data-action="delete" data-id="'+l.id+'">'+icon('trash')+' Удалить</button></div>':'')+'</div>'+error;
}
function renderRows() {
  document.querySelector('#course-title').textContent=course.title;
  const count=course.lectures.filter(l=>l.exists).length;
  const noun=count%10===1&&count%100!==11?'презентация':count%10>=2&&count%10<=4&&!(count%100>=12&&count%100<=14)?'презентации':'презентаций';
  document.querySelector('#course-meta').innerHTML='<span>'+icon('layers')+' '+course.topics.length+' тем</span><i></i><span>'+icon('book')+' '+course.lectures.length+' лекций</span><i></i><span>'+icon('play')+' '+count+' '+noun+'</span>';
  hoursSummary();
  rows.innerHTML=course.topics.map(t=>'<tr class="topic-row"><th colspan="7"><span class="topic-number">'+esc(t.number.padStart(2,'0'))+'</span><span>'+esc(t.title)+'</span></th></tr>'+
    t.lectures.map(id=>{
      const l=course.lectures.find(x=>x.id===id), open=opened.has(id);
      return '<tr class="lecture-row"><td><button class="lecture-toggle" data-action="toggle" data-id="'+id+'" aria-expanded="'+open+'"><span class="chev '+(open?'expanded':'')+'">'+icon('chevron')+'</span><span class="lecture-number">'+esc(l.number)+'</span><span>'+esc(l.title)+'</span></button>'+hoursCell(l,'semester')+'</td><td class="duration">'+icon('clock')+' '+(l.minutes??'—')+' мин</td><td>'+actionCell(l)+'</td><td>'+hoursCell(l,'lecture')+theoryCell(l)+'</td><td>'+assessmentCell(l,'control')+'</td><td>'+hoursCell(l,'practice')+assessmentCell(l,'practice')+'</td><td>'+hoursCell(l,'self')+'</td></tr>'+
        (open?'<tr class="detail-row"><td colspan="7"><div class="detail-content">'+detail(l)+'</div></td></tr>':'');
    }).join('')).join('');
  if(menu) {
    const trigger=rows.querySelector('[data-action="menu"][data-id="'+menu+'"]');
    const popup=trigger?.parentElement.querySelector('.popover');
    if(trigger&&popup) {
      const rect=trigger.getBoundingClientRect();
      popup.style.position='fixed';popup.style.right='auto';
      popup.style.left=Math.max(8,Math.min(innerWidth-200,rect.right-190))+'px';
      popup.style.top=Math.max(8,Math.min(innerHeight-190,rect.bottom+5))+'px';
    }
  }
}
function assessmentCell(l,kind) {
  const a=l.assessment?.[kind];
  if(a===undefined || a===null)return '';
  if(kind==='practice'&&!a.scope)
    return '<a class="btn compact" title="'+esc(a.message)+'" href="/practice?lecture='+l.id+'">Уточнить</a>';
  const exists=kind==='control'?a:a.exists;
  const url=kind==='control'?'/control?scope='+l.id:'/practice?lecture='+l.id;
  return '<a class="btn compact" href="'+url+'">'+icon(exists?'edit':'plus')+' '+(exists?'Открыть':'Создать')+'</a>';
}
function theoryCell(l) {
  const t=l.theory||{}, job=t.job;
  if(job?.state==='running')return '<span class="running" role="status"><i class="spinner"></i> Создаётся…</span>';
  if(t.exists)return '<a class="btn compact" href="/theory?id='+l.id+'">'+icon('edit')+' Открыть</a>';
  return '<button class="btn compact" data-action="theory" data-id="'+l.id+'">'+icon('plus')+' Создать</button>'+
    (['error','incomplete'].includes(job?.state)?'<a class="theory-error-link" href="/theory?id='+l.id+'&job='+job.id+'">'+
      (job.state==='incomplete'?'Неполный черновик':job.recover?'Восстановить текст':'Посмотреть ошибку')+'</a>':'');
}
async function load() {
  try {const fresh=await api('/api/course');if(hoursDraft)return;course=fresh;renderRows();document.querySelector('#home-error').textContent='';}
  catch(e){document.querySelector('#home-error').textContent=e.message;}
}
function confirmAction(action,id) {
  const l=course.lectures.find(x=>x.id===id);
  pending={action,id};
  const regen=action==='regenerate', del=action==='delete';
  document.querySelector('#dialog-title').textContent=del?'Удалить презентацию?':'Создать заново?';
  document.querySelector('#dialog-text').textContent=del?'Удалить презентацию лекции '+l.number+'? Содержание карты курса останется без изменений.':'Презентация лекции '+l.number+' будет заменена после успешной генерации.'+(l.edited?' Ручные изменения останутся в резервной копии.':'');
  document.querySelector('#wishes-label').hidden=del;
  document.querySelector('#wishes').value='';
  document.querySelector('#dialog-confirm').textContent=del?'Удалить':'Создать заново';
  dialog.showModal();
}
async function generate(id,confirm=false,wishes='') {
  const l=course.lectures.find(x=>x.id===id);
  l.job={state:'running'};renderRows();
  try {await api('/api/decks/'+id+'/generate',{confirm,wishes});}
  catch(e){toast(e.message);await load();}
}
rows.addEventListener('click',async e=>{
  const b=e.target.closest('[data-action]');if(!b)return;
  const {action,id}=b.dataset;
  if(action==='toggle'){opened.has(id)?opened.delete(id):opened.add(id);menu=null;renderRows();}
  else if(action==='theory'){const lecture=course.lectures.find(x=>x.id===id);openTheoryGenerator(lecture);}
  else if(action==='menu'){menu=menu===id?null:id;renderRows();}
  else if(action==='generate'){await generate(id);}
  else {menu=null;renderRows();confirmAction(action,id);}
});
document.addEventListener('click',e=>{if(menu&&!e.target.closest('.action-wrap')){menu=null;renderRows();}});
dialog.addEventListener('close',async()=>{
  if(dialog.returnValue!=='confirm'||!pending)return;
  const {action,id}=pending;pending=null;
  if(action==='regenerate')await generate(id,true,document.querySelector('#wishes').value);
  if(action==='delete'){
    try {
      const result=await api('/api/decks/'+id+'/delete',{});
      toast('Презентация перемещена в корзину');
      const button=document.createElement('button');button.textContent=' Восстановить';button.className='restore-link';
      button.onclick=async()=>{try{await api('/api/restore',{trash:result.trash});toast('Презентация восстановлена');await load();}catch(e){toast(e.message);}};
      document.querySelector('#toast').append(button);await load();
    }
    catch(e){toast(e.message);}
  }
});
setInterval(async()=>{
  if(!course||hoursDraft)return;
  try{
    const jobs=await api('/api/status');
    let changed=false;
    for(const l of course.lectures){
      const old=l.job?.state, job=jobs[l.id];
      if(old!==job?.state||l.job?.message!==job?.message){changed=true;if(old!==job?.state&&job?.state==='error')toast(job.message);if(old!==job?.state&&job?.state==='done')toast('Презентация создана');}
    }
    if(changed||course.lectures.some(l=>l.theory?.job?.state==='running'))await load();
  }catch{}
},2500);
load();
