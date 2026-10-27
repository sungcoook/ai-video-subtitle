/* Read-only saved-caption heuristics. No audio, mutations, or model calls. */
'use strict';
window.SubtitleQuality = (() => {
 const LIMITS=Object.freeze({gapSeconds:10,shortSeconds:1,longSeconds:7,cps:18,
  minCpsCharacters:10,minRepeatCharacters:8,unspacedRepeatCharacters:16,
  repeatGapSeconds:2,overlapToleranceSeconds:.1,gapLeadSeconds:.5});
 const TYPES=Object.freeze({gap:'자막 공백 확인 필요',short:'표시 시간이 짧은 자막',
  long:'표시 시간이 긴 자막',cps:'읽기 부담이 높은 자막',repeat:'동일 문구 반복 확인 필요',time:'시간 정보 확인 필요',garbled:'문자 확인 필요'});
 function normalized(text){return String(text??'').normalize('NFC').replace(/\s+/gu,' ').trim();}
 function suspicious(text){
  const value=String(text??'');
  if(value.includes('\uFFFD'))return '표시할 수 없는 문자가 있습니다. 원문과 음성을 확인해주세요.';
  if(/[\u0590-\u05ff\u0600-\u06ff\u0400-\u04ff]{2}/u.test(value))return '다른 문자 체계가 포함되어 있습니다. 정상 외국어일 수도 있습니다.';
  return '';
 }
 function analyze(segments,videoDuration){
  const candidates=[],counts=Object.fromEntries(Object.keys(TYPES).map(type=>[type,0]));
  let previous=null,frontier=null;
  for(let index=0;index<segments.length;index++){
   const s=segments[index],start=s.start,end=s.end,text=normalized(s.saved_text);
   const characters=Array.from(text).length,visible=Array.from(text.replace(/\s/gu,'')).length;
   const finite=Number.isFinite(start)&&Number.isFinite(end),duration=finite?end-start:NaN;
   const valid=finite&&start>=0&&duration>0;
   const reasons=[];
   const add=(type,detail)=>{if(!reasons.some(r=>r.type===type))reasons.push({type,label:TYPES[type],detail});};
   const issue=suspicious(text);if(issue)add('garbled',issue);
   if(!valid)add('time','시작·종료 시각 또는 0초 이하 구간을 확인해주세요.');
   if(valid){
    if(Number.isFinite(videoDuration)&&videoDuration>0&&end>videoDuration+LIMITS.overlapToleranceSeconds)
     add('time','영상 길이를 초과하는 종료 시각입니다.');
    if(previous?.valid&&start<previous.start)add('time','앞선 자막보다 시작 시각이 이릅니다.');
    if(frontier&&start<frontier.end-LIMITS.overlapToleranceSeconds)
     add('time',`앞선 자막과 ${LIMITS.overlapToleranceSeconds}초를 초과하여 시간이 겹칩니다.`);
    if(frontier&&start-frontier.end>=LIMITS.gapSeconds){
     candidates.push({id:'gap:'+index,segmentId:frontier.id,start:frontier.end,end:start,
      targetTime:Math.max(0,frontier.end-LIMITS.gapLeadSeconds),
      reasons:[{type:'gap',label:TYPES.gap,detail:`${(start-frontier.end).toFixed(1)}초 동안 자막이 없습니다. 무음·화면 전환·인식 누락을 구별할 수 없습니다.`}]});
     counts.gap++;
    }
    if(duration<LIMITS.shortSeconds)add('short',`표시 시간 ${duration.toFixed(2)}초 · 짧은 발화일 수도 있습니다.`);
    if(duration>LIMITS.longSeconds)add('long',`표시 시간 ${duration.toFixed(2)}초 · 긴 설명은 정상일 수도 있습니다.`);
    if(visible>=LIMITS.minCpsCharacters&&characters/duration>LIMITS.cps)
     add('cps',`공백 포함 ${characters}자 / ${duration.toFixed(2)}초 = ${(characters/duration).toFixed(1)} CPS`);
    if(previous?.valid&&start>=previous.start&&start-previous.end<=LIMITS.repeatGapSeconds&&text===previous.text
       &&visible>=LIMITS.minRepeatCharacters&&(text.includes(' ')||visible>=LIMITS.unspacedRepeatCharacters))
     add('repeat','인접 자막의 전체 문구가 같습니다. 의도적인 반복인지 영상과 대조해주세요.');
   }
   if(reasons.length){
    candidates.push({id:'cue:'+index,segmentId:s.id,start:finite?start:null,end:finite?end:null,
     targetTime:Number.isFinite(start)&&start>=0?start:frontier?.end||0,reasons});
    for(const reason of reasons)counts[reason.type]++;
   }
   if(valid&&(!frontier||end>frontier.end))frontier={end,id:s.id};
   previous={start,end,text,valid};
  }
  return {total:segments.length,candidates,counts};
 }
 return {LIMITS,TYPES,analyze,suspicious};
})();
