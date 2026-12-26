let hoursDraft=null, hoursDirty=false;
const hourEl=id=>document.getElementById('hours-'+id);
function hoursCell(l,f){
  const row=(hoursDraft||course.hours).rows[l.id], val=row[f];
  const shared=l.assessment.practice.kind==='topic' && course.topics.some(t=>t.lectures.includes(l.id)&&t.lectures.length>1);
  function input(k,label){
    const title={lecture:'Часы лекции',practice:'Часы практики',self:'Часы СРС'}[k]||label;
    const attrs='data-lecture="'+l.id+'" data-hour="'+k+'" aria-label="'+title+' '+l.number+'"';
    return '<label class="hours-field">'+label+(k==='work'?'<textarea rows="4" '+attrs+'>'+esc(row[k])+'</textarea>':
      '<input '+attrs+(k==='semester'?' maxlength="40"':' inputmode="decimal"')+' value="'+esc(row[k])+'" placeholder="Не указано">')+'</label>';
  }
  if(f==='semester')return hoursDraft?input('semester','Семестр'):
    (val?'<small class="hour-note">Семестр '+esc(val)+'</small>':'');
  if(f==='practice'){
    const lab=hoursDraft?input('lab','Лаб. часы'):
      (row.lab?'<div class="hour-value">Лаб. '+esc(row.lab)+' ч</div>':'');
    if(val===undefined)return lab+'<small class="hour-note">Практика в первой строке темы</small>';
    const practice=hoursDraft?input('practice','Практ. часы'):
      (val?'<div class="hour-value">Практ. '+esc(val)+' ч</div>':'');
    return (lab+practice||'<div class="hour-value">Не указано</div>')+
      (shared?'<small class="hour-note">Практ. часы на всю тему</small>':'');
  }
  let html=hoursDraft?input(f,'Часы'):'<div class="hour-value">'+(val?esc(val)+' ч':'Не указано')+'</div>';
  if(f==='self')html+=hoursDraft?input('work','Вид СРС'):row.work?'<details class="hours-work"><summary>Вид работы</summary><p>'+esc(row.work)+'</p></details>':'';
  return html;
}
function hoursSummary(){
  const t=course.hours.totals;
  const hours=item=>item.value?esc(item.value)+' ак. ч':'Не указано';
  const notes=[];
  if(t.total.partial)notes.push('Неполные данные');
  if(hoursDraft)notes.push('Итоги сохранённой редакции');
  hourEl('totals').innerHTML='<th scope="row">Всего по курсу — '+hours(t.total)+
    (notes.length?'<small>'+notes.join(' · ')+'</small>':'')+'</th><td></td><td></td>'+
    '<td>'+hours(t.lecture)+'</td><td></td><td>'+hours(t.combined??t.practice)+'</td><td>'+hours(t.self)+'</td>';
}
function hoursMode(edit){
  hoursDraft=edit?{revision:course.hours.revision,rows:structuredClone(course.hours.rows)}:null;
  hoursDirty=false;
  hourEl('edit').hidden=edit;
  hourEl('save').hidden=hourEl('cancel').hidden=!edit;
  document.getElementById('course-edit').disabled=edit;
  hourEl('status').textContent=edit?'Заполните лабораторные или практические часы. Если указаны оба значения, они суммируются. Общую практику укажите один раз в первой строке темы.':'';
  renderRows();
}
document.getElementById('lecture-rows').addEventListener('input',e=>{
  const {lecture,hour}=e.target.dataset;
  if(!hour||!hoursDraft)return;
  hoursDraft.rows[lecture][hour]=e.target.value;
  hoursDirty=true;
  hourEl('status').textContent='Есть несохранённые изменения';
});
window.addEventListener('beforeunload',e=>{if(hoursDirty){e.preventDefault();e.returnValue='';}});
async function hoursSave(download){
  const sheet=document.querySelector('.course-sheet');
  sheet.inert=true;
  try{
    course.hours=await api('/api/course-hours',hoursDraft);
    hoursMode(false);
    hourEl('status').textContent='Часы сохранены';
    if(download)location.href='/api/course-hours.docx';
  }catch(e){hourEl('status').textContent=e.message;}
  finally{sheet.inert=false;}
}
hourEl('edit').onclick=()=>{if(course)hoursMode(true);};
hourEl('cancel').onclick=()=>hoursMode(false);
hourEl('save').onclick=()=>hoursSave(false);
hourEl('download').onclick=()=>{if(hoursDirty)hourEl('dialog').showModal();else location.href='/api/course-hours.docx';};
hourEl('back').onclick=()=>hourEl('dialog').close();
hourEl('both').onclick=()=>{hourEl('dialog').close();hoursSave(true);};
