import json, re, datetime as dt, pathlib, time, urllib.robotparser, urllib.parse, urllib.request
from bs4 import BeautifulSoup
import requests
ROOT=pathlib.Path(__file__).resolve().parent
DATA=ROOT/'site'/'data.js'
TZ=dt.timezone(dt.timedelta(hours=8))
UA='PersonalMedicalJobs/1.0 (public announcement link monitor)'
CITY_TERMS={'长沙':'长沙 湘江新区 湘雅医院 湘雅二医院 湘雅三医院 湘雅口腔 湘雅医学院 湖南航天医院 湖南中医药大学 湖南省中医院 湖南省人民医院 湖南省儿童医院 湖南省妇幼 湖南省肿瘤医院 湖南大学医院 浏阳 宁乡 望城 芙蓉区 天心区 岳麓 开福 雨花区', '株洲':'株洲 醴陵 攸县 茶陵 炎陵 湘东医院 省直中医医院 三三一医院', '湘潭':'湘潭 湘乡 韶山 江麓医院 雨湖 岳塘'}
MED=re.compile(r'医院|卫生院|卫生服务|医疗|医卫|卫健|卫生健康|卫生事业|医师|医生|村医|妇幼|医学人才|医学毕业|卫生系统')
HIRE=re.compile(r'招聘|招募|招录|人才引进|引进.*人才|人才需求|诚聘|校园招聘|招考|选拔.*人才|招收')
EXCLUDE=re.compile(r'拟聘|拟录|拟用|入围|体检|考察|成绩|资格复审|资格审查|准考证|笔试|面试|试班|核减|取消岗位|降低开考|结果公示|递补|录用名单|更正|延期|规培|规范化培训|博士后|科研助理|研究生招生')
DATE=re.compile(r'(20\d{2})\s*[-年./]\s*(\d{1,2})\s*[-月./]\s*(\d{1,2})')

def now(): return dt.datetime.now(TZ).isoformat(timespec='seconds')
def getdate(text):
    m=DATE.search(text)
    if m:
        try: return dt.date(*map(int,m.groups())).isoformat()
        except ValueError: pass
    return ''
def cityof(t):
    # Explicit local terms first; avoid assuming every provincial announcement is in Changsha.
    if '湘雅医学院附属株洲' in t: return '株洲'
    for city in ('株洲','湘潭','长沙'):
        if any(k in t for k in CITY_TERMS[city].split()): return city
    if re.search(r'湖南省.*(卫生健康委|卫健委)|省直.*事业单位',t): return '待核实'
    return ''
def read_data():
    return json.loads(DATA.read_text(encoding='utf-8').removeprefix('window.JOBS = ').strip().removesuffix(';'))
def write_data(data):
    temp=DATA.with_suffix('.tmp'); temp.write_text('window.JOBS = '+json.dumps(data,ensure_ascii=False).replace('</','<\\/')+';\n',encoding='utf-8'); temp.replace(DATA)
def parse(html,source):
    soup=BeautifulSoup(html,'html.parser'); found=[]; seen=set()
    for a in soup.find_all('a',href=True):
        t=' '.join(a.get_text(' ',strip=True).split()).strip('· ')
        attr=' '.join(str(a.get('title','')).split())
        if len(attr)>len(t) and HIRE.search(attr): t=attr
        if len(t)<9 or not HIRE.search(t) or not MED.search(t) or EXCLUDE.search(t): continue
        url=urllib.parse.urljoin(source['url'],a['href']); p=urllib.parse.urlsplit(url)
        if p.scheme not in ('http','https') or url in seen or url==source['url']: continue
        if source.get('radar') and not re.search(r'/article/\d+',p.path): continue
        # Only article-like links on known news lists; exclude navigation and sidebar category links.
        if not source.get('radar') and (p.path.endswith('/') or p.path.endswith('/index.html')): continue
        city=source['city'] if source['city']!='按标题识别' else cityof(t)
        if not city: continue
        # Ignore cross-region hotspot cards in city aggregators where explicit region differs.
        if source.get('radar'):
            explicit=cityof(t)
            if explicit and explicit not in (city,'待核实'): continue
            parent=a.find_parent(['li','tr','article']) or a.parent
            context=parent.get_text(' ',strip=True)
            if '医疗' not in context:
                context=parent.parent.get_text(' ',strip=True) if parent.parent else context
            if '医疗' not in context or re.search(r'娄底|岳阳市|邵阳|衡阳|郴州|永州|益阳|怀化|常德|张家界|湘西',t): continue
        else: parent=a.find_parent(['li','tr','article']) or a.parent
        date=getdate(parent.get_text(' ',strip=True))
        if not date:
            for sibling in (a.next_sibling,parent.next_sibling):
                if sibling is not None:
                    text=sibling.get_text(' ',strip=True) if hasattr(sibling,'get_text') else str(sibling)
                    if len(text)<55 and getdate(text): date=getdate(text); break
        if not date:
            m=re.search(r'/(20\d{2})(\d{2})/(?:t)?(20\d{6})',p.path)
            if m: date=getdate(m[3][:4]+'-'+m[3][4:6]+'-'+m[3][6:])
            m=re.search(r'/(20\d{2})(\d{2})(\d{2})/',p.path)
            if m: date=getdate('-'.join(m.groups()))
        if date and date>dt.datetime.now(TZ).date().isoformat(): date=''
        seen.add(url); found.append(dict(title=t,city=city,date=date,url=url,source=source['name'],kind=source['kind'],first_seen=now()[:10]))
    return found

def permitted(url):
    p=urllib.parse.urlsplit(url); robots=urllib.parse.urlunsplit((p.scheme,p.netloc,'/robots.txt','',''))
    try:
        r=requests.get(robots,headers={'User-Agent':UA},timeout=12)
        if r.status_code==404: return True
        if not r.ok: return False
        rp=urllib.robotparser.RobotFileParser(); rp.parse(r.text.splitlines()); return rp.can_fetch(UA,url)
    except requests.RequestException: return False

def main():
    old=read_data(); alljobs={j['url']:j for j in old['jobs']}; statuses=[]
    sources=json.loads((ROOT/'sources.json').read_text(encoding='utf-8'))
    for s in sources:
        status=dict(name=s['name'],url=s['url'],kind=s['kind'],checked=now())
        try:
            if not permitted(s['url']): raise ValueError('robots.txt 不允许或无法确认访问许可')
            r=requests.get(s['url'],headers={'User-Agent':UA},timeout=20); r.raise_for_status()
            if not r.encoding or r.encoding.lower()=='iso-8859-1': r.encoding=r.apparent_encoding
            jobs=parse(r.text,s)
            for j in jobs:
                if j['url'] in alljobs:
                    prev=alljobs[j['url']]; j['first_seen']=prev['first_seen']; j['date']=j['date'] or prev['date']
                alljobs[j['url']]=j
            status.update(state='ok' if jobs else 'check',count=len(jobs),detail='已提取候选公告' if jobs else '未识别公告，请人工检查栏目（不等于无招聘）')
        except (requests.RequestException,ValueError) as e: status.update(state='error',count=0,detail=str(e)[:180])
        statuses.append(status); print(status['name'],status['state'],status['count'],flush=True); time.sleep(1)
    # Retain prior announcements even when the source is unavailable; do not infer open/closed.
    cutoff=(dt.datetime.now(TZ).date()-dt.timedelta(days=180)).isoformat()
    jobs=[j for j in alljobs.values() if (j['date'] or j['first_seen'])>=cutoff]
    jobs.sort(key=lambda j:(j['date'] or j['first_seen'],j['kind']=='官方'),reverse=True)
    write_data(dict(jobs=jobs,statuses=statuses,updated=now(),seed=False))
if __name__=='__main__': main()
