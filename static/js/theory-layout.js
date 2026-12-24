// Shared by the editor and the local PDF renderer.
window.TheoryLayout=(()=>{
  const gap=14;
  const number=(value,min,max)=>{
    if(!/^\d+$/.test(value||''))return null;
    const n=Number(value);return n>=min&&n<=max?n:null;
  };
  function settings(row){
    const width=number(row?.dataset.frameWidth,80,1200);
    const height=number(row?.dataset.frameHeight,60,1000);
    const fit=row?.dataset.frameFit;
    return width&&height&&['contain','cover'].includes(fit)?{width,height,fit}:null;
  }
  function figures(row){return Array.from(row.children).filter(el=>el.matches('figure'));}
  function maxWidth(row){
    const count=Math.max(2,figures(row).length);
    return Math.max(1,Math.floor((row.getBoundingClientRect().width-gap*(count-1))/count));
  }
  function applyRow(row){
    const value=settings(row), count=Math.max(1,figures(row).length);
    if(!value){
      for(const key of ['--frame-width','--frame-ratio','--frame-max','--frame-fit','--frame-gap','--print-frame-max'])row.style.removeProperty(key);
      return;
    }
    row.style.setProperty('--frame-width',value.width+'px');
    row.style.setProperty('--frame-ratio',value.width+' / '+value.height);
    row.style.setProperty('--frame-max','calc((100% - '+gap*(count-1)+'px) / '+count+')');
    row.style.setProperty('--frame-fit',value.fit);
    row.style.setProperty('--frame-gap',gap+'px');
    row.style.setProperty('--print-frame-max','calc(235mm * '+(value.width/value.height)+')');
  }
  function apply(root){root.querySelectorAll('.image-row').forEach(applyRow);}
  function wrap(figure){
    const img=figure.querySelector('img');if(!img||img.parentElement.classList.contains('image-frame'))return;
    const frame=document.createElement('div');frame.className='image-frame';
    img.before(frame);frame.append(img);
  }
  function unwrap(figure){
    const frame=figure.querySelector('.image-frame');if(frame)frame.replaceWith(...frame.childNodes);
  }
  function sync(row){
    if(!row?.classList.contains('image-row'))return;
    figures(row).forEach(fig=>settings(row)?wrap(fig):unwrap(fig));applyRow(row);
  }
  function set(row,width,height,fit){
    row.dataset.frameWidth=String(width);row.dataset.frameHeight=String(height);row.dataset.frameFit=fit;
    sync(row);
  }
  return {settings,figures,maxWidth,applyRow,apply,wrap,unwrap,sync,set};
})();
