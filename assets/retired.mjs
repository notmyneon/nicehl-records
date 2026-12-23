import {enableTableSorting,sortableHeader} from './sortable-tables.mjs?v=retired-1';
const $=id=>document.getElementById(id),esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const num=n=>Number(n||0).toLocaleString('en-CA',{maximumFractionDigits:1});
// Career and team-season averages use the same starting-slot FPts and GP totals.
const fppgCell=stats=>{
 const points=Number(stats?.FPts),games=Number(stats?.GP);
 const average=Number.isFinite(points)&&Number.isFinite(games)&&games>0?points/games:null;
 return average===null?'<td>—</td>':`<td data-sort-value="${average}">${average.toLocaleString('en-CA',{minimumFractionDigits:2,maximumFractionDigits:2})}</td>`;
};
let data;
function render(){
 const season=$('retiredSeason').value,group=$('retiredGroup').value,query=$('retiredSearch').value.trim().toLowerCase();
 const players=data.players.filter(p=>(season==='all'||p.lastSeason===season)&&(group==='all'||p.group===group)&&p.playerName.toLowerCase().includes(query));
 const seasons=season==='all'?[...data.seasons].reverse():[season];
 $('retiredTables').innerHTML=seasons.map(s=>{const list=players.filter(p=>p.lastSeason===s).sort((a,b)=>b.stats.FPts-a.stats.FPts||a.playerName.localeCompare(b.playerName));return `<article class="panel"><h2>${esc(s.replace('-','–'))}</h2>${s===data.latestSeason?'<p class="note">Awaiting later-season data. Players from this season are not classified as retired.</p>':`<p class="note">${list.length} players · Last appeared this season, with no appearance in any later recorded season.</p><div class="table-wrap"><table><thead><tr>${['Player','Seasons','Teams','League career FPts','Final-season FPts','Career GP','Career FPts/GP'].map((h,i)=>`<th scope="col">${sortableHeader(h,i)}</th>`).join('')}</tr></thead><tbody>${list.length?list.map(p=>`<tr><td><button class="player-link" data-player="${data.players.indexOf(p)}">${esc(p.playerName)}</button><small>${p.group==='goalies'?'Goalie':'Skater'}</small></td><td>${p.seasonCount}</td><td>${p.teamCount}</td><td>${num(p.stats.FPts)}</td><td>${num(p.finalPoints)}</td><td>${num(p.stats.GP)}</td>${fppgCell(p.stats)}</tr>`).join(''):'<tr><td colspan="7" class="empty">No players match these filters.</td></tr>'}</tbody></table></div>`}</article>`;}).join('');
 $('retiredCount').textContent=`${players.length} players shown · League career points combine all teams.`;
}
function details(index){const p=data.players[index];$('playerTitle').textContent=p.playerName;$('playerDetails').innerHTML=`<p class="note">Last recorded appearance: ${esc(p.lastSeason)} · ${num(p.stats.FPts)} league career FPts</p><div class="table-wrap"><table><thead><tr>${['Season','Team','FPts','GP','FPts/GP'].map((h,i)=>`<th>${sortableHeader(h,i)}</th>`).join('')}</tr></thead><tbody>${[...p.seasonStats].sort((a,b)=>b.season.localeCompare(a.season)).map(s=>`<tr><td>${esc(s.season)}</td><td><a href="team.html?id=${encodeURIComponent(s.franchiseId)}#alumni">${esc(s.teamName)}</a></td><td>${num(s.stats.FPts)}</td><td>${num(s.stats.GP)}</td>${fppgCell(s.stats)}</tr>`).join('')}</tbody></table></div>`;$('playerDialog').showModal();}
async function init(){try{const r=await fetch('data/nicehl-retired.json');if(!r.ok)throw Error('Could not load retired players.');data=await r.json();$('retiredSeason').insertAdjacentHTML('beforeend',[...data.seasons].reverse().map(s=>`<option value="${s}">${s.replace('-','–')}</option>`).join(''));for(const id of ['retiredSeason','retiredGroup'])$(id).addEventListener('change',render);$('retiredSearch').addEventListener('input',render);$('retiredTables').addEventListener('click',e=>{const b=e.target.closest('[data-player]');if(b)details(Number(b.dataset.player));});$('closePlayer').addEventListener('click',()=>$('playerDialog').close());$('status').hidden=true;render();}catch(e){$('status').textContent=e.message;$('status').classList.add('error');}}
enableTableSorting(document);init();
