"""Public activity data only; no account cookies or API tokens are used."""
from collections import Counter
from datetime import date,datetime,timedelta,timezone as utc_timezone
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import tempfile
import time
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

CONFIG=Path.home()/'.config/laptop-activity/config.json'
CACHE=Path.home()/'.cache/laptop-activity'
LEETCODE_QUERY='''query LaptopActivity($username: String!, $year: Int) {
  allQuestionsCount { difficulty count }
  matchedUser(username: $username) {
    username
    submitStatsGlobal { acSubmissionNum { difficulty count } }
    userCalendar(year: $year) { submissionCalendar }
  }
}'''

def read(path,default=None):
    try:return json.loads(path.read_text())
    except (OSError,ValueError):return default if default is not None else {}

def write(path,data):
    path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    fd,name=tempfile.mkstemp(dir=path.parent,prefix='.activity-')
    with os.fdopen(fd,'w') as out:json.dump(data,out,indent=2)
    Path(name).replace(path)

def download(url):
    request=urllib.request.Request(url,headers={'User-Agent':'LaptopActivityWidget/1.0'})
    with urllib.request.urlopen(request,timeout=25) as response:raw=response.read(5*1024*1024+1)
    if len(raw)>5*1024*1024:raise ValueError('Unexpectedly large activity response')
    return raw

def download_leetcode(username,year):
    # Read-only public profile query. No login, browser cookies or third-party API.
    body=json.dumps({'query':LEETCODE_QUERY,'variables':{'username':username,'year':year}}).encode()
    request=urllib.request.Request('https://leetcode.com/graphql/',data=body,headers={
        'User-Agent':'LaptopActivityWidget/1.1','Content-Type':'application/json',
        'Referer':'https://leetcode.com/u/'+urllib.parse.quote(username,safe='')+'/'})
    with urllib.request.urlopen(request,timeout=25) as response:raw=response.read(5*1024*1024+1)
    if len(raw)>5*1024*1024:raise ValueError('Unexpectedly large LeetCode response')
    return json.loads(raw)

def leetcode(data,username,year):
    if not isinstance(data,dict) or data.get('errors'):raise ValueError('LeetCode profile query unavailable')
    payload=data.get('data')
    user=payload.get('matchedUser') if isinstance(payload,dict) else None
    if not isinstance(user,dict) or str(user.get('username','')).casefold()!=username.casefold():
        raise ValueError('LeetCode profile unavailable or belongs to a different user')
    def counts(rows):
        if not isinstance(rows,list):raise ValueError('LeetCode problem counts unavailable')
        result={}
        for row in rows:
            if isinstance(row,dict) and row.get('difficulty') in ['All','Easy','Medium','Hard']:
                value=row.get('count')
                if type(value) is not int or value<0:raise ValueError('Invalid LeetCode problem count')
                result[row['difficulty']]=value
        if 'All' not in result:raise ValueError('LeetCode total problem count unavailable')
        return result
    stats=user.get('submitStatsGlobal')
    solved=counts(stats.get('acSubmissionNum') if isinstance(stats,dict) else None)
    available=counts(payload.get('allQuestionsCount'))
    calendar_data=user.get('userCalendar')
    raw=calendar_data.get('submissionCalendar') if isinstance(calendar_data,dict) else None
    if not isinstance(raw,str):raise ValueError('LeetCode submission calendar unavailable')
    calendar_data=json.loads(raw)
    if not isinstance(calendar_data,dict):raise ValueError('Invalid LeetCode calendar')
    daily=Counter()
    for stamp,count in calendar_data.items():
        if not isinstance(stamp,str) or not stamp.isdigit() or type(count) is not int or count<0:
            raise ValueError('Invalid LeetCode calendar entry')
        # These epoch values encode LeetCode's calendar day at UTC midnight.
        # Local-zone conversion would move cells onto the previous day in New York.
        day=datetime.fromtimestamp(int(stamp),utc_timezone.utc).date()
        if day.year==year:daily[day.isoformat()]+=count
    cells={day:{'count':n,'level':min(4,1+(n>1)+(n>4)+(n>9)) if n else 0} for day,n in daily.items()}
    return cells,{'solved':solved['All'],'available':available['All'],
                  'difficulty':{name:{'solved':solved[name],'available':available[name]}
                    for name in ['Easy','Medium','Hard'] if name in solved and name in available}}

class Contributions(HTMLParser):
    def __init__(self):
        super().__init__();self.cells={};self.ids={};self.tip=None
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=='td' and a.get('data-date'):
            day=a['data-date'];date.fromisoformat(day)
            self.cells[day]={'level':int(a.get('data-level',0)),'count':None}
            self.ids[a.get('id')]=day
        if tag=='tool-tip':self.tip=a.get('for')
    def handle_endtag(self,tag):
        if tag=='tool-tip':self.tip=None
    def handle_data(self,text):
        if self.tip in self.ids:
            match=re.search(r'([\d,]+) contributions?',text)
            if match:self.cells[self.ids[self.tip]]['count']=int(match[1].replace(',',''))
            elif 'No contributions' in text:self.cells[self.ids[self.tip]]['count']=0

def github(raw,year):
    parser=Contributions();parser.feed(raw.decode())
    cells={k:v for k,v in parser.cells.items() if k.startswith(str(year)+'-')}
    if not cells or any(v['count'] is None for v in cells.values()):raise ValueError('GitHub calendar format unavailable')
    return cells

def codeforces(rows,year,timezone):
    counts=Counter(datetime.fromtimestamp(row['creationTimeSeconds'],ZoneInfo(timezone)).date().isoformat() for row in rows)
    return {day:{'count':n,'level':min(4,1+(n>1)+(n>4)+(n>9))} for day,n in counts.items() if day.startswith(str(year)+'-')}


def synchronize(provider):
    if provider not in {'github','codeforces','leetcode'}:raise ValueError('Unsupported activity provider')
    cfg=read(CONFIG);username=cfg[provider];year=datetime.now(ZoneInfo(cfg.get('timezone','America/New_York'))).year
    now=datetime.now().astimezone().isoformat()
    if provider=='github':
        cells=github(download('https://github.com/users/'+urllib.parse.quote(username,safe='')+'/contributions'),year)
        total=sum(v['count'] for v in cells.values());unit='contributions'
    elif provider=='codeforces':
        rows=[];offset=1;cutoff=int(datetime(year,1,1,tzinfo=ZoneInfo(cfg.get('timezone','America/New_York'))).timestamp())
        for page in range(20):
            if page:time.sleep(2.1)
            url='https://codeforces.com/api/user.status?'+urllib.parse.urlencode({'handle':username,'from':offset,'count':1000})
            data=json.loads(download(url))
            if data.get('status')!='OK':raise ValueError('Codeforces profile unavailable')
            batch=data['result'];rows.extend(batch)
            if len(batch)<1000 or batch[-1]['creationTimeSeconds']<cutoff:break
            offset+=1000
        else:raise ValueError('Submission history exceeds the configured request budget')
        cells=codeforces(rows,year,cfg.get('timezone','America/New_York'));total=sum(v['count'] for v in cells.values());unit='submissions'
    elif provider=='leetcode':
        cells,problem_stats=leetcode(download_leetcode(username,year),username,year)
        total=sum(v['count'] for v in cells.values());unit='submissions'
    else:raise ValueError('Unknown provider')
    result={'provider':provider,'username':username,'year':year,'cells':cells,'total':total,'unit':unit,'updated':now}
    if provider=='leetcode':result['problems']=problem_stats
    write(CACHE/(provider+'.json'),result);return result

if __name__=='__main__':
    import sys
    result=synchronize(sys.argv[1]);print(json.dumps({k:result[k] for k in ['provider','year','total','unit','updated']}))
