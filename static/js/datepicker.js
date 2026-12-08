/* Custom Jalali (Shamsi) date picker - vanilla JS, RTL, Persian digits.
   The hidden input submits a Gregorian ISO date (YYYY-MM-DD). */
(function () {
  "use strict";

  var MONTHS_FA = ["فروردین","اردیبهشت","خرداد","تیر","مرداد","شهریور","مهر","آبان","آذر","دی","بهمن","اسفند"];
  var MONTHS_EN = ["Farvardin","Ordibehesht","Khordad","Tir","Mordad","Shahrivar","Mehr","Aban","Azar","Dey","Bahman","Esfand"];
  var DOW_FA = ["ش","ی","د","س","چ","پ","ج"];           // Sat..Fri (week starts Saturday)
  var DOW_EN = ["Sa","Su","Mo","Tu","We","Th","Fr"];

  /* ---- Jalali math (mirrors jalali.py) ---- */
  var BREAKS = [-61,9,38,199,426,686,756,818,1111,1181,1210,1635,2060,2097,2192,2262,2324,2394,2456,3178];
  function div(a,b){return Math.floor(a/b);} function mod(a,b){return a-div(a,b)*b;}
  function jalCal(jy){
    var bl=BREAKS.length, gy=jy+621, leapJ=-14, jp=BREAKS[0], jm, jump=0, leap, n, i;
    for(i=1;i<bl;i++){ jm=BREAKS[i]; jump=jm-jp; if(jy<jm)break;
      leapJ=leapJ+div(jump,33)*8+div(mod(jump,33),4); jp=jm; }
    n=jy-jp;
    leapJ=leapJ+div(n,33)*8+div(mod(n,33)+3,4);
    if(mod(jump,33)===4&&jump-n===4)leapJ+=1;
    var leapG=div(gy,4)-div((div(gy,100)+1)*3,4)-150;
    var march=20+leapJ-leapG;
    if(jump-n<6)n=n-jump+div(jump+4,33)*33;
    leap=mod(mod(n+1,33)-1,4); if(leap===-1)leap=4;
    return {leap:leap, gy:gy, march:march};
  }
  function g2d(gy,gm,gd){
    var a=Math.floor((14-gm)/12), y=gy+4800-a, m=gm+12*a-3;
    return gd+Math.floor((153*m+2)/5)+365*y+Math.floor(y/4)-Math.floor(y/100)+Math.floor(y/400)-32045;
  }
  function d2g(jdn){
    var a=jdn+32044, b=Math.floor((4*a+3)/146097), c=a-Math.floor((146097*b)/4),
        d=Math.floor((4*c+3)/1461), e=c-Math.floor((1461*d)/4),
        m=Math.floor((5*e+2)/153);
    return { year: 100*b+d-4800+Math.floor(m/10),
             month: m+3-12*Math.floor(m/10),
             day: e-Math.floor((153*m+2)/5)+1 };
  }
  function j2d(jy,jm,jd){
    var r=jalCal(jy);
    return g2d(r.gy,3,r.march)+(jm-1)*31-div(jm,7)*(jm-7)+jd-1;
  }
  function isLeap(jy){ return jalCal(jy).leap===0; }
  function monthLength(jy,jm){ return jm<=6?31:(jm<=11?30:(isLeap(jy)?30:29)); }
  function jalaliToday(){
    var now=new Date();
    var g=d2g(g2d(now.getFullYear(),now.getMonth()+1,now.getDate()));
    return {jy:0,jm:0,jd:0,_g:g,
            get:function(){var r=j2dInfo(g); return r;}};
  }
  function j2dInfo(g){ // gregorian {year,month,day} -> jalali
    var jdn=g2d(g.year,g.month,g.day), gy=g.year, jy=gy-621, r=jalCal(jy),
        jdn1f=g2d(gy,3,r.march), kd=jdn-jdn1f, jm, jd;
    if(kd>=0){
      if(kd<=185){ jm=1+div(kd,31); if(jm>6)jm+=1; jd=mod(kd,31)+1; return {jy:jy,jm:jm,jd:jd}; }
      kd-=186;
    } else { jy-=1; kd+=179; if(r.leap===1)kd+=1; }
    jm=7+div(kd,30); jd=mod(kd,30)+1;
    return {jy:jy,jm:jm,jd:jd};
  }
  function isoFromJalali(jy,jm,jd){
    var g=d2g(j2d(jy,jm,jd));
    return g.year+"-"+String(g.month).padStart(2,"0")+"-"+String(g.day).padStart(2,"0");
  }
  function faDigits(s){ return String(s).replace(/[0-9]/g,function(d){return "۰۱۲۳۴۵۶۷۸۹"[d];}); }
  // Weekday index, Saturday=0 .. Friday=6. JS getDay(): Sunday=0..Saturday=6.
  // Correct mapping: (getDay + 1) % 7  ->  Sat(6)->0, Sun(0)->1, Fri(5)->6.
  function gweekdaySat0(g){
    return (new Date(g.year, g.month - 1, g.day).getDay() + 1) % 7;
  }

  /* ---- Widget ---- */
  function initPicker(input){
    var lang = input.getAttribute("data-lang") === "en" ? "en" : "fa";
    var months = lang==="en"?MONTHS_EN:MONTHS_FA;
    var dows = lang==="en"?DOW_EN:DOW_FA;
    var digits = lang==="en"?function(x){return String(x);}:faDigits;
    var hidden = document.getElementById("f-due");

    var wrap = document.createElement("div");
    wrap.className = "duepicker";
    input.parentNode.insertBefore(wrap, input);
    wrap.appendChild(input);

    var panel = document.createElement("div");
    panel.className = "dp-panel"; panel.hidden = true;
    panel.setAttribute("role","dialog"); panel.setAttribute("aria-label", lang==="en"?"date picker":"انتخاب تاریخ");
    wrap.appendChild(panel);

    var todayJ = j2dInfo({year:new Date().getFullYear(),month:new Date().getMonth()+1,day:new Date().getDate()});
    var todayJdn = j2d(todayJ.jy, todayJ.jm, todayJ.jd);
    // data-no-past="1" on the input disables choosing past days
    var noPast = input.getAttribute("data-no-past") === "1";
    var view = { jy: todayJ.jy, jm: todayJ.jm };
    var selected = null; // {jy,jm,jd}
    var focusDay = null;

    if (hidden && hidden.value) {
      var parts = hidden.value.split("-");
      var gsel = {year:+parts[0], month:+parts[1], day:+parts[2]};
      var jsel = j2dInfo(gsel);
      selected = jsel; view.jy = jsel.jy; view.jm = jsel.jm;
      input.value = digits(jsel.jd)+" "+months[jsel.jm-1]+" "+digits(jsel.jy);
    }

    function render(){
      var ml = monthLength(view.jy, view.jm);
      var firstJdn = j2d(view.jy, view.jm, 1);
      var firstG = d2g(firstJdn);
      // weekday index with Saturday=0 (column of the 1st of the month)
      var startIdx = gweekdaySat0(firstG);
      var html = '<div class="dp-head">' +
        '<button type="button" class="dp-nav" data-nav="-1" aria-label="'+(lang==="en"?"previous month":"ماه قبل")+'">›</button>' +
        '<span class="dp-title" dir="'+(lang==="en"?"ltr":"rtl")+'">'+months[view.jm-1]+" "+digits(view.jy)+'</span>' +
        '<button type="button" class="dp-nav" data-nav="1" aria-label="'+(lang==="en"?"next month":"ماه بعد")+'">‹</button></div>';
      html += '<div class="dp-grid" role="grid">';
      for (var i=0;i<7;i++) html += '<div class="dp-dow">'+dows[i]+"</div>";
      for (var b=0;b<startIdx;b++) html += '<button type="button" class="dp-day empty" tabindex="-1" aria-hidden="true"></button>';
      for (var d=1; d<=ml; d++){
        var cls = "dp-day";
        if (d===todayJ.jd && view.jy===todayJ.jy && view.jm===todayJ.jm) cls += " today";
        if (selected && selected.jy===view.jy && selected.jm===view.jm && selected.jd===d) cls += " selected";
        if (((startIdx + d - 1) % 7) === 6) cls += " friday";
        // disable past days when this picker requires a future/today date
        var dayJdn = j2d(view.jy, view.jm, d);
        var disabled = (noPast && dayJdn < todayJdn);
        html += '<button type="button" class="'+cls+(disabled?' dp-disabled':'')+'" data-day="'+d+'"'+(disabled?' disabled':'')+' tabindex="'+(d===1?"0":"-1")+'" aria-label="'+digits(d)+" "+months[view.jm-1]+'">'+digits(d)+"</button>";
      }
      html += "</div>";
      html += '<div class="dp-foot">' +
        '<button type="button" class="btn btn-sm btn-primary" data-act="today">'+(lang==="en"?"Today":"امروز")+"</button>" +
        '<button type="button" class="btn btn-sm btn-ghost" data-act="clear">'+(lang==="en"?"Clear":"پاک کردن")+"</button></div>";
      panel.innerHTML = html;
    }

    function open(){ panel.hidden=false; render(); var f=panel.querySelector(".dp-day:not(.empty)"); if(f)f.focus(); document.addEventListener("keydown",onKey,true); }
    function close(){ panel.hidden=true; document.removeEventListener("keydown",onKey,true); input.focus(); }
    function select(jy,jm,jd){
      selected = {jy:jy,jm:jm,jd:jd};
      if (hidden) hidden.value = isoFromJalali(jy,jm,jd);
      input.value = digits(jd)+" "+months[jm-1]+" "+digits(jy);
      close();
    }
    function onKey(ev){
      if (ev.key === "Escape"){ ev.preventDefault(); close(); return; }
      var active = document.activeElement;
      if (!active || !active.classList || !active.classList.contains("dp-day") || active.classList.contains("empty")) return;
      var day = +active.getAttribute("data-day");
      if (["ArrowRight","ArrowLeft","ArrowUp","ArrowDown"].indexOf(ev.key) === -1) return;
      ev.preventDefault();
      var ml = monthLength(view.jy, view.jm);
      var newDay = day;
      if (ev.key==="ArrowLeft") newDay = day+1;   // RTL: left = next day
      if (ev.key==="ArrowRight") newDay = day-1;  // RTL: right = previous day
      if (ev.key==="ArrowUp") newDay = day-7;
      if (ev.key==="ArrowDown") newDay = day+7;
      if (newDay < 1){ view.jm -= 1; if (view.jm<1){view.jm=12;view.jy-=1;} newDay = monthLength(view.jy,view.jm)+newDay; render(); focusLast(newDay); return; }
      if (newDay > ml){ view.jm += 1; if (view.jm>12){view.jm=1;view.jy+=1;} newDay = newDay-ml; render(); focusFirst(newDay); return; }
      render(); focusDay=newDay;
      var el = panel.querySelector('[data-day="'+newDay+'"]'); if (el) el.focus();
    }
    function focusFirst(d){ var el=panel.querySelector('[data-day="'+(d||1)+'"]'); if(el)el.focus(); }
    function focusLast(d){ var ml=monthLength(view.jy,view.jm); var el=panel.querySelector('[data-day="'+(d||ml)+'"]'); if(el)el.focus(); }

    panel.addEventListener("click", function(ev){
      var nav = ev.target.closest("[data-nav]");
      if (nav){ view.jm += +nav.getAttribute("data-nav");
        if (view.jm>12){view.jm=1;view.jy+=1;} if (view.jm<1){view.jm=12;view.jy-=1;}
        render(); return; }
      var dayBtn = ev.target.closest("[data-day]");
      if (dayBtn && !dayBtn.classList.contains("empty")){ select(view.jy, view.jm, +dayBtn.getAttribute("data-day")); return; }
      var act = ev.target.closest("[data-act]");
      if (act){ if (act.getAttribute("data-act")==="today"){ select(todayJ.jy,todayJ.jm,todayJ.jd); }
        else { selected=null; if(hidden)hidden.value=""; input.value=""; close(); } }
    });
    input.addEventListener("click", function(){ panel.hidden ? open() : close(); });
    document.addEventListener("click", function(ev){
      if (!panel.hidden && !wrap.contains(ev.target)) close();
    });
  }

  document.addEventListener("DOMContentLoaded", function(){
    var inputs = document.querySelectorAll("[data-jalali-picker]");
    for (var i=0;i<inputs.length;i++) initPicker(inputs[i]);
  });
})();
