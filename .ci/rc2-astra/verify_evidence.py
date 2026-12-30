#!/usr/bin/env python3
"""Fail unless critical sanitized evidence, JSON and screenshots are present.

This script only reads files under --evidence-dir.  It never reads or uploads
raw /tmp logs.  Missing critical JSON, missing/unsafe sanitized logs, missing
screenshots, or a failed sanitization/run gate makes the step fail.
"""
import argparse
import datetime as dt
from collections import Counter
import hashlib
import json
import math
import os
import pathlib
import re
import struct
import sys
from urllib.parse import urlsplit, parse_qs
from verify_run_identity import EXPECTED_BASE, EXPECTED_BASE_TREE, EXPECTED_REF, EXPECTED_PATHS, MANIFEST_PATH

REQUIRED_SCREENSHOTS = [
    "list-text-open.png",
    "list-text-back.png",
    "list-dot-light.png",
    "list-dot-dark.png",
    "list-grid-390.png",
    "list-paginate-success.png",
    "list-more-800.png",
    "list-feed-800.png",
    "list-text-800.png",
    "list-grid-800.png",
    "list-split-text-1200.png",
    "magazine-text-open.png",
    "magazine-text-back.png",
    "magazine-dot-light.png",
    "magazine-dot-dark.png",
    "paginate-ok.png",
    "paginate-cancel.png",
    "rtl-text-open.png",
    "rtl-text-back.png",
    "rtl-dot-light.png",
    "rtl-dot-dark.png",
]
EXPECTED_FEED_LABELS = ["list", "magazine", "paginate_ok", "paginate_cancel", "rtl"]
EXPECTED_PAGE2_LABELS = ["list", "paginate_ok", "paginate_cancel"]
RESIZES = [(label, stage, width, f'{label}-resize-{stage}-{width}.png')
           for label in ('list','magazine') for stage,width in [('before',750),('wide',800),('return',750)]]
REQUIRED_SCREENSHOTS.extend(row[3] for row in RESIZES)
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PREFIX = dict(list='list', magazine='mag', paginate_ok='pagok', paginate_cancel='pagcancel', rtl='rtl')
FIVE = [(0.5,0.5),(.25,.25),(.75,.25),(.25,.75),(.75,.75)]
BROWSER_LIST_FIELDS = set('checks failures external_requests mark_read_responses feed_responses page2_gates frames late negatives scenarios assets dot feeds edge_swipe unexpected_failures'.split())
BROWSER_SECTION_FIELDS = ('rtl', 'sheet800', 'magazine_return', 'pagination_touch')
BROWSER_FIELDS = BROWSER_LIST_FIELDS | set(BROWSER_SECTION_FIELDS) | set('schema run_identity run_id run_attempt event_sha parent_sha ref uid base started_at passed failed finished_at'.split())


def require(condition, why):
    if not condition:
        raise ValueError(why)


def unique_object(pairs):
    require(len(dict(pairs)) == len(pairs), 'duplicate JSON key')
    return dict(pairs)


def digest(value):
    return hashlib.sha256(value).hexdigest()


def canonical(x):
    if type(x) in (float,int):
        require(math.isfinite(x),'invalid sample number')
        return ['n',struct.pack('>d',x or 0).hex()]
    if isinstance(x,list): return ['a',[canonical(v) for v in x]]
    if isinstance(x,dict): return ['o',[[k,canonical(x[k])] for k in sorted(x)]]
    return x


def sample_digest(value):
    return digest(json.dumps(canonical(value),ensure_ascii=False,separators=(',',':'),allow_nan=False).encode())


def identity_ok(pre, post, result):
    # Reconstruct the exact canonical manifest independently of the checkout.
    hashes = pre['file_hashes']
    paths = [p for p in EXPECTED_PATHS if p != MANIFEST_PATH]
    manifest = ''.join(f'{hashes[p]}  {p}\n' for p in paths).encode()
    fixed = dict(head_sha=os.environ['RC2_REVIEW_HEAD'], head_tree=os.environ['RC2_REVIEW_TREE'],
                 manifest_sha256=os.environ['RC2_REVIEW_MANIFEST'], parent_sha=EXPECTED_BASE,
                 parent_tree=EXPECTED_BASE_TREE, origin_main_sha=EXPECTED_BASE, origin_main_tree=EXPECTED_BASE_TREE,
                 base_commit=EXPECTED_BASE, base_tree=EXPECTED_BASE_TREE, event_before='0'*40, event_name='push',
                 ref=EXPECTED_REF, expected_ref=EXPECTED_REF, changed_paths=EXPECTED_PATHS, verified_file_bytes=len(paths))
    return (pre == result['run_identity'] and result['parent_sha'] == EXPECTED_BASE and
            pre['head_sha'] == pre['event_sha'] == pre['event_after'] == result['event_sha'] and
            sorted(hashes) == paths and all(re.fullmatch('[a-f0-9]{64}', h) for h in hashes.values()) and
            digest(manifest) == pre['manifest_sha256'] and all(pre[k] == v for k,v in fixed.items()) and
            all(post[k] == v for k,v in pre.items() if k != 'checks') and
            all(r['ok'] is True and r['checks'] and all(c['pass'] is True for c in r['checks']) for r in (pre,post)) and
            post['checks'][:len(pre['checks'])] == pre['checks'] and
            all(post['browser_result'][k] == result[k] for k in ('run_id','run_attempt','event_sha','ref','passed','failed')))


def load_json(path, errors, name):
    if not path.is_file():
        errors.append("missing_json:%s" % name)
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"),object_pairs_hook=unique_object,
                          parse_constant=lambda _: require(False,'nonfinite JSON'))
        if not isinstance(data, dict):
            raise ValueError('object required')
        return data
    except Exception as error:  # noqa: BLE001
        errors.append("invalid_json:%s:%s" % (name, type(error).__name__))
        return None


def check_png(path, errors):
    if not path.is_file():
        errors.append("missing_screenshot:%s" % path.name)
        return
    try:
        raw = path.read_bytes()
    except OSError as error:
        errors.append("unreadable_screenshot:%s:%s" % (path.name, type(error).__name__))
        return
    if len(raw) < 64 or not raw.startswith(PNG_SIGNATURE) or raw[12:16] != b'IHDR' or raw[-8:-4] != b'IEND':
        errors.append("invalid_png:%s" % path.name)


def cleanup_ok(record, phase, never_created=False):
    if never_created and phase != 'host':
        return False
    expected = {'phase':phase, 'state':'not_created' if never_created else 'cleaned',
                'rc2net_processes_after':None if never_created else 0, 'remaining_paths':0,
                'checked_paths':8 if phase == 'boundary' else 9, 'errors':0}
    return record == expected and all(type(record[k]) is type(v) for k,v in expected.items())


def cleanup_contract():
    host = dict(phase='host',state='cleaned',rc2net_processes_after=0,remaining_paths=0,checked_paths=9,errors=0)
    absent = dict(host,state='not_created',rc2net_processes_after=None)
    boundary = dict(host,phase='boundary',checked_paths=8)
    cases = {
        'created_cleaned':cleanup_ok(host,'host') and cleanup_ok(boundary,'boundary'),
        'skipped_not_created':cleanup_ok(absent,'host',True),
        'unknown_rejected':not cleanup_ok(dict(host,state='unknown'),'host'),
        'missing_rejected':not cleanup_ok(None,'host',True),
        'absent_after_start_rejected':not cleanup_ok(absent,'host'),
        'invented_zero_rejected':not cleanup_ok(dict(absent,rc2net_processes_after=0),'host',True),
        'process_leak_rejected':not cleanup_ok(dict(host,rc2net_processes_after=1),'host'),
        'path_leak_rejected':not cleanup_ok(dict(absent,remaining_paths=1),'host',True),
        'error_rejected':not cleanup_ok(dict(boundary,errors=1),'boundary'),
    }
    print(json.dumps(dict(ok=all(cases.values()), cases=cases)))
    return 0 if all(cases.values()) else 1


def dependencies_ok(record, run_id, attempt):
    if (record.get('ok') is not True or record.get('stage') != 'ready' or
            record.get('run_id') != run_id or record.get('run_attempt') != attempt or
            record.get('host_install') is not False or record.get('host_service') is not False or
            not re.fullmatch(r'[78]\.\d+\.\d+', record.get('version',''))):
        return False
    if not all(re.fullmatch('[a-f0-9]{64}',record.get('sha256',{}).get(name,'')) for name in ('redis-server','redis-cli')):
        return False
    tries = record.get('attempts',[])
    if record.get('redis') == 'runner':
        return tries == []
    if record.get('redis') != 'download-extract-only' or len(tries) not in (1,2):
        return False
    last = tries[-1]
    packages = last.get('packages',{})
    return (last.get('ok') is True and last.get('stage') == 'validate' and last.get('number') == len(tries)
            and bool(packages.get('redis-server')) and packages['redis-server'] == packages.get('redis-tools'))


def controls_ok(controls):
    for name in ('back', 'next'):
        button = controls[name]
        if (button['usable'] is not True or button['displayed'] is not True or button['enabled'] is not True or
                min(button['width'],button['height']) < 44 or len(button['points']) != 5 or
                not button['owner'].startswith('BUTTON#') or 'NB-story-mobile-'+name not in button['owner'] or
                not all(p['owned'] is True and p['hit'] == p['stack'][0] and button['owner'] in p['stack'] and
                        p['x'] == button['left']+button['width']*u and p['y'] == button['top']+button['height']*v
                        for p,(u,v) in zip(button['points'],FIVE))):
            return False
    return True


def gate_ok(g, case):
    feed, hashes = case['feed_id'], case['hashes'][:12]
    if not isinstance(feed, int) or feed <= 0 or len(hashes) != 12 or len(set(hashes)) != 12:
        return False
    src, dst = hashes[5:7]
    def exact(url):
        u = urlsplit(url)
        return not u.scheme and not u.netloc and u.path in (f'/reader/feed/{feed}', f'/reader/feed/{feed}/') and parse_qs(u.query, keep_blank_values=True).get('page') == ['2']
    before, waiting, response, after = (g[k] for k in ('before','waiting','response','after'))
    if not (g['feed_id'] == feed and g['label'] == case['label'] and g['page'] == 2 and g['hits'] >= 1 and
            g['released'] is True and exact(g['url']) and exact(response['url']) and response['status'] == 200 and
            g['source_hash'] == src and g['target_hash'] == dst and g['page_hashes'] == hashes[6:] and
            g['initial'] == [{'story_hash':h, 'read_status':0} for h in hashes[6:]] and
            response['hashes'] == hashes[6:] and response['read_status'] == [0]*6 and
            before == {'hash':src,'loaded':False,'count':6,'pending':False} and
            waiting == {'hash':src,'focus':src,'from':src,'pending':True,'loaded':False,'held':True} and
            after['hash'] == dst and after['pending'] is False and after['same_element'] is True and after['mark_code'] == 1):
        return False
    if case['label'] == 'paginate_cancel':
        c = g['cancelled']
        return (c['held'] is True and c['hash'] == src and c['pending'] is False and c['loaded'] is False and
                c['reason'] in ('user_input','focus_moved') and after['reason'] == c['reason'] and
                after['bar'] is False and after['tag'] == 'A' and after['focus'] == c['focus'] == hashes[1])
    return (after['reason'] == 'completed' and after['visible'] is True and after['actionable'] is True and after['bar'] is True and
            after['tag'] == 'BUTTON' and after['focus'] == dst and controls_ok(after['controls']) and
            after['controls']['next']['focused'] is True)


def rect(r):
    require(isinstance(r,list) and len(r)==4 and all(type(x) in (int,float) and math.isfinite(x) for x in r)
            and r[0]<r[2] and r[1]<r[3], 'invalid rectangle')
    return r


def intersect(a,b):
    return [max(a[0],b[0]),max(a[1],b[1]),min(a[2],b[2]),min(a[3],b[3])]


def overlaps(a,b):
    if b is None: return False
    l,t,r,d = intersect(a,b)
    return l<r and t<d


def cropped(r, chain, viewport, scroll=None):
    out = intersect(rect(r),viewport)
    found = 0
    for name,x,y,box in chain:
        require(name in ('scroller','ancestor') and type(x) is bool and type(y) is bool and (x or y), 'clip axes')
        rect(box)
        if name=='scroller':
            found+=1
            require(x and y and box==scroll,'scroller clip')
        clipped = intersect(out,box)
        out = [clipped[i] if (x,y)[i%2] else out[i] for i in range(4)]
    require(found==int(scroll is not None),'missing or duplicate scroll clip')
    return rect(out)


def owned(owner,points,r,pattern):
    require(re.fullmatch(r'\d+(?:/\d+)*',owner) and len(points)==len(pattern),'hit path/count')
    ok=True
    for (x,y,path),(u,v) in zip(points,pattern):
        require(x==r[0]+(r[2]-r[0])*u and y==r[1]+(r[3]-r[1])*v,'hit coordinates')
        ok &= path==owner or path.startswith(owner+'/')
    return ok


def same_position(first, current):
    a,b=first['anchor'],current['anchor']
    reflow=(first['viewport'][2]!=current['viewport'][2] and
            first['client'][2]-first['client'][0]!=current['client'][2]-current['client'][0])
    return (all(a[k]==b[k] for k in ('hash','block','text','offset','y')) and
            abs(a['relative']-b['relative'])<=2 and (reflow or abs(first['scrollTop']-current['scrollTop'])<844))


def normalized(s):
    return re.sub(r'\s+', '', s.replace('\u200f','').replace('\u200e',''))


def fixture_text(case,h,kind,index):
    label=case['label']; prefix=PREFIX[label]; n=case['hashes'].index(h)+1
    if kind in ('headline','title'):
        return f'RC2 Astra {prefix} 长标题 {n:02d}：手机文本模式返回、下一篇与两行截断验证，这是一段足够长以确保标题换行并在手机上保持两行截断的文字。'
    if kind=='preview':
        return f'RC2 Astra {prefix} RSS 摘要 {n:02d}：用于列表/杂志布局、文本模式返回栏和未读圆点验证。第二段包含足够的文字，让内容预览和正文都能正常显示。'
    if kind=='body':
        if index==1: return f'RC2_ASTRA_FULLTEXT_{h}：这是合成保存全文的第一段，用于验证文本模式下的返回栏与下一篇。'
        if index==2: return '第二段：在 390px 手机上，列表与杂志布局都应保留可见的返回按钮、下一篇按钮和正确的列表锚点。'
        require((label,n) in (('list',3),('magazine',5)) and 3<=index<=16,'unknown paragraph')
        return f'RC2_BODY_{h}_{index-3:02d}：'+'跨栏重排后仍应读到同一段落与字符，不能跳到另一处。'*8
    require(kind in ('date','published'),'unknown text')
    date=dt.datetime.fromtimestamp(case['timestamps'][h],dt.timezone.utc)
    days=(dt.date.fromisoformat(case['day'])-date.date()).days
    require(days in (0,1),'stale feed')
    rtl=label=='rtl'; clock=date.strftime('%H:%M')
    if kind=='date': return (('Yesterday, ' if rtl else '昨天，') if days else '')+clock
    if rtl:
        months='يناير فبراير مارس أبريل مايو يونيو يوليو أغسطس سبتمبر أكتوبر نوفمبر ديسمبر'.split()
        return ('Yesterday, ' if days else 'Today, ')+f'{date.day} {months[date.month-1]} {date.year} {clock}'
    return ('昨天，' if days else '今天，')+f'{date.year}年{date.month}月{date.day}日 {clock}'


def verify_geometry(frame,meta,probe,case):
    view=frame['viewport']; mode=meta['mode']; h=meta['hash']; label=meta['label']
    rail=rect(frame['rail']); bar=frame['bar']; ask=frame['ask']; ar=rect(ask['rect'])
    sc=rect(frame['client']); client=cropped(view,frame['scrollClips'],view,sc); safe=client[:]
    require(frame['layout']=='NB-layout-'+('magazine' if label=='magazine' else 'list') and
            frame['view']=='text' and frame['pending'] is False and frame['target'] and
            sc[3]-sc[1]==frame['clientHeight'] and 0<=frame['scrollTop']<=frame['scrollHeight']-frame['clientHeight']+1,
            'reading context')
    outer=rect(frame['scroller'])
    require(all(abs(x-y)<=20 for x,y in zip(sc,outer)) and all(x>=y-1 for x,y in zip(sc[:2],outer[:2]))
            and all(x<=y+1 for x,y in zip(sc[2:],outer[2:])),'scroller vs client')
    if view[2]<=768:
        require(rail[2]-rail[0]>rail[3]-rail[1] and rail[3]>=view[3]-1 and rail[0]<=1 and rail[2]>=view[2]-1,'bottom rail')
        if overlaps(safe,rail): safe[3]=min(safe[3],rail[1])
    else:
        require(rail[3]-rail[1]>rail[2]-rail[0] and rail[1]<=1 and ar[1]<view[3]/3,'vertical rail')
        if overlaps(safe,rail):
            if rail[0]<=safe[0]: safe[0]=max(safe[0],rail[2])
            elif rail[2]>=safe[2]: safe[2]=min(safe[2],rail[0])
    if bar is not None:
        rect(bar)
        if overlaps(safe,bar) and bar[1]<=safe[1]+1: safe[1]=max(safe[1],bar[3])
    require(rect(safe)==frame['safe'],'wrong safe viewport')
    require(set(ask)=={'rect','clips','owner','tab','enabled','points'} and ask['enabled'] is True and
            type(ask['tab']) is int and ask['tab']>=0 and probe['adjacent'] in ('dashboard','continue-reading') and
            probe==dict(key='Shift+Tab,Shift+Tab,Tab,Tab' if view[2]==800 else 'Shift+Tab,Tab',
                         owner=ask['owner'],tab=ask['tab'],drawerInert=True,oldFocused=False,restored=True,
                         reverse=ask['owner'],adjacent=probe['adjacent'],forward=probe['adjacent'],
                         fromCollapse=True if view[2]==800 else None)
            and cropped(ar,ask['clips'],view)==ar==intersect(ar,rail) and min(ar[2]-ar[0],ar[3]-ar[1])>=44
            and owned(ask['owner'],ask['points'],ar,FIVE),'Ask geometry/keyboard')
    require([p['name'] for p in frame['paging']]==(['back','next'] if bar else []),'paging set')
    for pos,p in enumerate(frame['paging']):
        r=rect(p['rect'])
        require(set(p)=={'name','rect','owner','points','enabled','focused'} and p['enabled'] is True and
                min(r[2]-r[0],r[3]-r[1])>=44 and intersect(r,client)==r and not overlaps(r,rail) and
                frame['actions'][pos]==r and owned(p['owner'],p['points'],r,FIVE),'paging geometry')
        if p['name']=='next': require(p['focused'] is frame['focus'][2],'next focus')
    if mode=='row':
        require(frame['selected']==[] and frame['detail'] is None and bar is None and frame['feedbar'],'wrong returned row')
        require(frame['focus'] in (['BODY',None,False],['A',h,False]),'unexpected return focus')
        required={'title','preview','date'}
    else:
        require(frame['active']==frame['detail']==h and frame['selected']==[h] and
                (view[2]>768)==(bar is None) and (view[2]>768)==bool(frame['feedbar']), 'wrong selected article/chrome')
        required={'body'} if mode=='resize' else {'headline'} if mode=='title' else {'headline','published','body'}
    if meta['stage']=='source' or meta['file'] in ('list-paginate-success.png','paginate-ok.png'):
        require(frame['focus']==['BUTTON',h,True],'wrong pagination focus')
    elif label=='paginate_cancel': require(frame['focus']==['A',case['hashes'][1],False],'cancel focus')
    elif mode!='row': require(frame['focus'] in (['BODY',None,False],['A',h,False]),'unexpected touch focus')
    seen=set(); anchors=[]; owners=set(); inventory={}; roles=Counter()
    for item in frame['inventory']:
        require(set(item)=={'owner','hash','kind','index','text','glyphs','box'} and item['owner'] not in inventory,'invalid census')
        owner=item['owner']; story=item['hash']; kind=item['kind']; index=item['index']
        require(story in case['hashes'] and type(index) is int and item['text'].strip(),'unknown census row')
        actual=normalized(item['text']); expected_text=normalized(fixture_text(case,story,kind,index))
        if kind in ('date','published'):
            # Intl hour:'numeric' may pad the hour for some ICU versions.
            actual=re.sub(r'(?<!\d)0(\d:\d\d)$',r'\1',actual)
            expected_text=re.sub(r'(?<!\d)0(\d:\d\d)$',r'\1',expected_text)
        require(actual==expected_text,'fixture text '+kind)
        roles[story,kind,index]+=1
        if kind in ('headline','published','body'): require(story==h and mode!='row','foreign article')
        if kind not in ('headline','body'): require(index==-1,'unexpected index')
        offsets=[g[0] for g in item['glyphs']]
        if offsets: rect(item['box'])
        require(offsets==sorted(set(offsets)),'duplicate or reordered character')
        inventory[owner]=item
    rows={s for s,k,i in roles if k=='title'}
    require(len(frame['domRows']) in (6,12,16) and frame['domRows']==case['hashes'][:len(frame['domRows'])] and
            set(frame['domRows'])==rows and h in rows,'incomplete DOM rows')
    expected=Counter((s,k,-1) for s in rows for k in ('title','preview','date'))
    if mode!='row':
        expected[h,'headline',0]=expected[h,'published',-1]=1
        count=16 if (label,case['hashes'].index(h)) in (('list',2),('magazine',4)) else 2
        for i in range(1,count+1): expected[h,'body',i]=1
    require(roles==expected,'missing or extra DOM elements')
    for block in frame['blocks']:
        require(set(block)=={'kind','hash','index','owner','text','lines'} and block['lines'] and
                block['owner'] not in owners and block['text'].strip(),'duplicate/empty text')
        owners.add(block['owner'])
        kind=block['kind']; text=block['text']; story=block['hash']
        require(kind in {'title','date','preview','headline','published','body'} and story in case['hashes'],'unknown text')
        if kind in {'headline','published','body'}: require(story==h and mode!='row','wrong detail')
        item=inventory[block['owner']]
        require(all(item[k]==block[k] for k in ('kind','hash','index','owner','text')),'DOM identity')
        glyphs={g[0]:g[1:] for g in item['glyphs']}; consumed=[]
        for line in block['lines']:
            require(set(line)=={'raw','painted','clips','start','end','points','full','glyph','character','interval','visible','run'} and
                    0<=line['start']<line['end']<=len(text) and text[line['start']:line['end']].strip(),'empty line')
            raw=line['raw']; painted=cropped(raw,line['clips'],view,sc)
            require(line['clips'][-len(frame['scrollClips']):]==frame['scrollClips'] and
                    line['interval']==text[line['start']:line['end']] and line['start']==line['character'],'line offset')
            run=[i for i in glyphs if line['start']<=i<line['end']]
            require(run and run==line['visible'] and line['run']==[[i,*glyphs[i]] for i in run],'visible interval')
            consumed.extend(run)
            unobscured=True
            for i in run:
                g,q,p=glyphs[i]
                require(text[i].strip() and cropped(g,line['clips'],view,sc)==q and overlaps(g,raw) and
                        intersect(q,painted)==q and not overlaps(q,ar) and not overlaps(q,rail),'glyph crop/overlap')
                unobscured &= owned(block['owner'],[p],q,[(.5,.5)]) and g==q
            require(line['start']<=line['character']<line['end'] and text[line['character']].strip() and
                    intersect(raw,rect(line['glyph']))==line['glyph'],'line has no text glyph')
            require(painted==line['painted'] and not overlaps(painted,ar) and not overlaps(painted,rail),'covered text')
            hit=owned(block['owner'],line['points'],painted,[(.125,.5),(.5,.5),(.875,.5)])
            full=hit and unobscured and raw==painted and not overlaps(raw,bar) and intersect(raw,safe)==raw
            if full:
                require(run==[i for i in range(line['start'],line['end']) if text[i].strip()] and
                        glyphs[line['character']][0]==line['glyph'],'incomplete glyph interval')
            require(line['full'] is full,'contradictory visible line')
            if not full or story!=h: continue
            if kind!='body' or mode=='resize' or block['index']==1: seen.add(kind)
            if (mode,kind) not in [('resize','body'),('title','headline')]: continue
            a=frame['anchor']
            if block['index']==a['block'] and a['rect']==raw and line['start']<=a['offset']<line['end']:
                require(a['text']==text and a['offset'] in run and a['glyph']==glyphs[a['offset']][0] and
                        ((mode=='title' and a['block']==0) or (mode=='resize' and a['block']>=3 and a['offset']>0)), 'wrong character')
                anchors.append(raw)
        require(consumed==list(glyphs),'unreported or duplicate glyphs')
    require(required<=seen,'missing visible '+str(required-seen))
    require(owners=={k for k,v in inventory.items() if v['glyphs']},'unreported visible element')
    if mode in ('resize','title'):
        a=frame['anchor']; r=rect(a['rect']); glyph=rect(a['glyph'])
        cycle=frame['cycle']; g=cycle['generation']
        require(set(cycle)=={'phase','generation'} and type(g) is int and g>=0,'generation')
        initial=meta['stage'] in ('before','headline')
        require(cycle['phase']==(None if initial else dict(resize=g,layout=g,restored=g,width=view[2],
                cause='reflow' if meta['stage']=='late' else 'resize')),'phase mismatch')
        require(set(a)==set('hash block text offset y glyph rect relative full status busy'.split()) and
                anchors==[r] and intersect(r,glyph)==glyph and intersect(r,safe)==r and a['hash']==h and
                a['full'] is True and a['busy'] is False and a['status']==('initial' if initial else 'restored') and
                a['relative']==r[1]-safe[1] and abs(a['relative']-a['y'])<=2,'unstable/clipped anchor')


def negative_cases(frame,m,probe,case,records):
    def reject(sample,keyboard,reason):
        try: verify_geometry(sample,m,keyboard,case)
        except ValueError as err:
            require(str(err).startswith(reason),'wrong negative predicate: '+str(err))
            return
        raise ValueError('negative example accepted: '+m['stage'])
    expected={'list-text-back.png':['offscreen','stripe','tabindex'],
              'paginate-ok.png':['other-story','marker','second','no-title','no-body']}.get(m['file'],[])
    require([n['variant'] for n in records]==expected,'counterexample coverage')
    for n in records:
        sample=n['sample']; variant=n['variant']; keyboard=n['keyboard']; h=m['hash']
        require(set(n)=={'id','sample','keyboard','variant'} and set(sample)==set(frame) and
                all(sample[k]==frame[k] for k in ('feed','active','row','focus','selected','viewport','detail')),'counterexample context')
        def target(kind,index):
            return next(b for b in sample['inventory'] if b['hash']==h and b['kind']==kind and b['index']==index)
        reason='missing visible '
        if variant=='other-story':
            donor=case['hashes'][0]
            require(all(normalized(target(k,i)['text'])==normalized(fixture_text(case,donor,k,i))
                        for k,i in [('headline',0),('body',1),('body',2)]),'foreign text fixture')
            reason='fixture text headline'
        elif variant=='marker':
            require(target('body',1)['text']=='RC2_ASTRA_FULLTEXT_'+h,'marker fixture')
            reason='fixture text body'
        elif variant=='second':
            require(target('body',2)['text']=='第二段：错误正文。','second paragraph fixture')
            reason='fixture text body'
        elif variant=='tabindex':
            require(sample['ask']['tab']==keyboard['tab']==-1 and keyboard['reverse'] is None,'negative Tab')
            reason='Ask geometry/keyboard'
        elif variant=='stripe':
            b=target('preview',-1)
            require(b['glyphs'] and any(not owned(b['owner'],[p],q,[(.5,.5)]) for _,_,q,p in b['glyphs']),'no glyph occluded')
        else:
            kind,i={'offscreen':('preview',-1),'no-title':('headline',0),'no-body':('body',1)}[variant]
            require(not target(kind,i)['glyphs'],'negative text still on screen')
            if variant=='offscreen': require(rect(target(kind,i)['box'])[3]<0,'preview did not leave viewport')
        reject(sample,keyboard,reason)
    if m['mode'] not in ('resize','title'): return
    a=frame['anchor']; item=next(b for b in frame['inventory'] if b['index']==a['block'])
    i,g=next((i,g) for i,g,_,_ in item['glyphs'] if i!=a['offset'] and g!=a['glyph'] and intersect(g,a['rect'])==g)
    reject(dict(frame,anchor=dict(a,glyph=g)),probe,'wrong character')
    wrong=dict(frame,anchor=dict(a,offset=i,glyph=g))
    require(not same_position(frame,wrong),'different character accepted in same text')
    if m['mode']=='title':
        reject(dict(frame,anchor=dict(a,block=1)),probe,'unstable/clipped anchor')


def verify_checks(result):
    # Success has one exact set of mandatory assertions. Failure-only diagnostics
    # cannot substitute for the assertion they describe.
    required={}
    frames={(f['meta']['label'],f['meta']['stage']):f for f in result['frames']}
    by_id={f['id']:f['before'] for f in result['frames']}
    def add(label,name,*stages):
        required[label,name]=[frames[label,s]['id'] for s in stages]
    for name in ('Node modules resolve from external tool cache outside checkout',
                 'browser executable and browser cache are outside checkout',
                 'browser JSON matches actual run id/attempt/event SHA/ref','test process is unprivileged',
                 'no external business requests attempted in browser'):
        add('global',name)
    for label in EXPECTED_FEED_LABELS:
        for name in ('server preference, document direction and rendered CJK glyphs',
                     'actual built module bundle, static bundles and icons load',
                     'real server feed response before open matches story_hash/read_status',
                     'real server feed response after reload matches story_hash/read_status',
                     'server read state confirms clicked and unclicked records'):
            add(label,label+': '+name)
        if label in ('list','magazine','rtl'):
            for theme in ('light','dark'):
                add(label,f'{label}-dot: {theme} same-screen read/unread dot visible, read hidden, 2-line clamp',f'{label}-dot-{theme}')
            add(label,'back has unobstructed touch area before tap','rtl-text-open' if label=='rtl' else 'tap-back')
        if label in ('list','magazine'):
            add(label,'next has unobstructed touch area before tap','tap-next')
            add(label,f'{label}: forced non-target -> real More sheet -> {label}+Text','layout')
            add(label,label+': touch text-mode open shows visible back/next inside viewport and single top bar',
                'touch-open' if label=='list' else 'magazine-text-open')
            for key in ('Enter','Space'):
                add(label,f'{label}: keyboard back {key} returns focus to original row link'+
                    (' and keeps the key off global hotkeys' if label=='list' else ''),'back-'+key)
            for stage in ('before','wide','return','rapid','late'):
                add(label,f'{label}: {stage} same character and safe offset',stage)
            add(label,label+': resize 750->800->750 keeps article open and syncs '+
                ('top bar/selected row/bar' if label=='list' else 'chrome'),'before','wide','return')
        if label in EXPECTED_PAGE2_LABELS:
            post={'list':'list-paginate-success','paginate_ok':'paginate-ok','paginate_cancel':'paginate-cancel'}[label]
            add(label,label+': exact held request, response and focus','source',post)
    add('paginate_ok','next has unobstructed touch area before tap','paginate-ok')
    add('paginate_ok','back has unobstructed touch area before tap','tap-back')
    reveal_check='magazine: List body reveal keeps the earlier unclicked story unread with scroll marking enabled'
    add('magazine',reveal_check)
    merged_check='magazine: coalesced programmatic scroll without input preserves unread state'
    add('magazine',merged_check)
    highlight_check='magazine: highlight scroll after body reveal without input preserves unread state'
    add('magazine',highlight_check)
    wheel_check='rtl: real wheel scroll marks the first story read and persists it'
    add('rtl',wheel_check)
    rebuild_check='magazine: programmatic scroll after 620px rebuild preserves unread state'
    add('magazine',rebuild_check)
    keyboard_check='rtl: selected article BODY ArrowDown scroll marks unread story and persists it'
    add('rtl',keyboard_check)
    for stage,name in [
        ('focus-mode','list: global shortcut f still toggles focus mode outside mobile buttons'),
        ('list-text-back','list: touch back restores top bar/selected row and real same-row anchor'),
        ('list-grid-390','list: Grid at <=768px (390) keeps baseline marker and adds no row-level dot'),
        ('next','list: touch next selects exact expected unread hash/fulltext, visible controls and no scroll jump'),
        ('next-back','list: touch back after next restores next-row visible anchor'),
        ('space-next','list: keyboard next Space selects exact next hash, keeps focus in bar, no scroll jump or global Space'),
        ('list-paginate-success','list: pagination Enter stays off global shortcuts'),
        ('jk','list: global j/k shortcuts still work while mobile button focus is active'),
        ('more-trigger','list: 800px text article keeps top bar and visible More + layout toggle'),
        ('list-more-800','list: 800px visible More sheet exposes Story layout/view segments'),
        ('list-feed-800','list: 800px visible More sheet Text->Feed keeps article/top bar/selected row'),
        ('shortcut-l','list: 800px in-reading Feed->Text via global l keeps article/top bar/selected row'),
        ('shortcut-h','list: 800px in-reading Text->Feed via global h keeps article/top bar/selected row'),
        ('list-text-800','list: 800px global h/l returns to Text with article/top bar/selected row'),
        ('list-grid-800','list: 800px visible layout popover Grid clears inline selection, keeps top bar and baseline Grid marker/no row dot'),
        ('popover-list','list: 800px visible layout popover List restores list/top bar'),
        ('split-trigger','list: 1200px visible More button'),
        ('list-split-text-1200','list: 1200px visible More sheet enters Split/Text; standalone Text tab unaffected'),
        ('magazine-text-back','magazine: touch back restores top bar and same-row anchor'),
        ('next','magazine: exact next article, only necessary reveal, both controls touchable'),
        ('next-back','magazine: nearest unobstructed collapsed target and stable scroll after touch back'),
        ('eighth','paginate_ok: physical center tap advances to exact eighth article'),
        ('layout','rtl: real More sheet reaches list+Text with html dir=rtl'),
        ('rtl-text-open','rtl: closed drawer clears the entire viewport and both controls are touchable'),
        ('rtl-text-open','rtl: text-mode back bar is visible inside viewport and single top bar'),
        ('rtl-text-back','rtl: touch back restores top bar and same-row anchor')]:
        add(name.split(':')[0],name,stage)
    require(result['passed']==len(required)==len(result['checks']),'mandatory assertion count')
    for c in result['checks']:
        label=c['label']; name=c['name']; detail=c['detail']; ids=c['frames']
        require(set(c)=={'label','name','frames','pass','optional','detail','binding'} and c['pass'] is True and
                c['optional'] is False and (detail==[] if name=='no external business requests attempted in browser' else bool(detail)) and
                ids==required.pop((label,name)) and
                c['binding']==sample_digest([label,name,ids,detail]),'mandatory assertion binding: '+name)
        if 'exact held request' in name:
            require(detail==next(g for g in result['page2_gates'] if g['label']==label),'contradictory page gate')
        if name in (reveal_check,merged_check,highlight_check):
            case=next(s for s in result['scenarios'] if s['label']==label)
            hashes=case['hashes']; first,target=hashes[0],hashes[4]
            before,trace,server,line=(detail[k] for k in ('before','trace','server','line'))
            require(detail['first']==first and detail['target']==before['hash']==detail['selected']==target and
                    before['safe'] is True and before['titleHit'] is True and before['scrollTop']==0<detail['top'] and
                    detail['viewport']=={'w':390,'h':726} and 'NB-layout-list' in detail['layout'].split() and
                    detail['view']=='text' and line['kind']=='.NB-feed-story-content p' and
                    'RC2_ASTRA_FULLTEXT_'+target in line['text'] and
                    0<=line['y']<line['bottom']<=detail['safeBottom']<line['bottom']+detail['top'], 'missing List reveal')
            fill=detail['fill']
            events=trace['events']
            if name==merged_check:
                require(len(trace['writes'])==1 and trace['inputs']==[], 'expected two writes without user input')
                w=trace['writes'][0]; pos=w['count']
                require(type(pos) is int and 0<=pos<len(events) and pos==w['priorEvents'] and
                        w['start']==before['scrollTop']<w['revealed']==w['baseline'] and
                        w['revealed']+16==w['final']==detail['top'] and w['guarded'] is True and w['sameGuard'] is True,
                        'missing distinct programmatic displacement during reveal')
                event=events[pos]
                require(event['pending'] is True and event['scrollInput'] is False and
                        event['baseline']==w['revealed'] and event['writes']==1 and
                        event['inputs']==0 and 0<=w['at']<=w['after']<=event['at'], 'wrong first native event after both writes')
                events=[event]
            else:
                require(trace['writes']==[], 'ordinary reveal must be unmodified')
            if name==highlight_check:
                h=detail['highlight']; start,end=h['before'],h['after']; a,b=h['revealIndex'],h['secondIndex']
                require(h['id']=='rc2-astra-after-reveal' and h['quote']=='RC2_ASTRA_FULLTEXT_'+target and
                        trace['inputs']==[] and type(a) is int and type(b) is int and 0<=a<b<len(events) and
                        type(start['eventCount']) is int and start['eventCount']==b, 'missing distinct highlight scroll event')
                first_event,second_event=events[a],events[b]
                require(not any(e['trusted'] is True and e['pending'] is True and e['guarded'] is True for e in events[:a]) and
                        first_event['pending'] is True and first_event['scrollInput'] is False and first_event['highlight'] is False and
                        first_event['inputs']==0 and first_event['status']=={'read':0,'dom':False} and
                        0<=first_event['at']<=first_event['releasedAt']<fill['issued']<=fill['after']['at']<=start['at']<
                        second_event['at']<=second_event['releasedAt']<=end['at'], 'highlight must follow the released body reveal')
                require(first_event['top']==start['top']==second_event['baseline']<second_event['top']==end['top'] and
                        second_event['highlight'] is True and second_event['trusted'] is True and second_event['hit'] in hashes[1:] and
                        all(s['active']==target and s['enabled'] is True and s['loading'] is False and s['pending'] is False and
                            s['guarded'] is False and s['eligible'] is True and s['unread'] is True and s['inputs']==0 and
                            s['status']=={'read':0,'dom':False} for s in (start,second_event,end)),
                        'missing unguarded programmatic highlight move with unread model and DOM')
                events=[first_event]
            require(trace['initial']==trace['final']=={'read':0,'dom':False} and trace['current'] is True and
                    trace['released'] is True and any(e['active']==target and e['top']==detail['top'] and
                    e['hit']==hashes[1] and e['loading'] is False and 0<=e['at']<=e.get('releasedAt',-1)<fill['issued'] and
                    all(e[k] is True for k in
                    ('trusted','enabled','eligible','unread','guarded','released')) for e in events),
                    'scroll marking unexercised or not released')
            require(fill['queued'] is True and fill['scheduled']==fill['count']+1 and
                    fill['issued']<fill['before']['at']<=fill['after']['at'] and
                    all(s['top']==detail['top'] and s['active']==target and s['hit']==hashes[1] and
                        s['enabled'] is True and s['eligible'] is True and s['unread'] is True and
                        s['loading'] is False and s['guarded'] is False for s in (fill['before'],fill['after'])),
                    'missing unguarded delayed fill after reveal')
            require(server==dict(url=f"/reader/feed/{case['feed_id']}?page=1&order=newest&read_filter=all",status=200,
                    rows=[[h,int(0<i<5)] for i,h in enumerate(hashes[:6])]) and detail['receipts']==[] and
                    not any(first in r['request_hashes']+r['response_hashes'] for r in result['mark_read_responses']),
                    'unclicked story marked read during reveal')
        if name==wheel_check:
            case=next(s for s in result['scenarios'] if s['label']==label)
            hashes=case['hashes']; first=hashes[0]; trace=detail['trace']; receipt=detail['receipt']
            before,events,after=(trace[k] for k in ('before','events','after'))
            require(detail['first']==first and before['top']==before['read']==0 and before['enabled'] is True and
                    before['loading'] is False and before['guarded'] is False and after['read']==1 and after['top']>0 and
                    any(w['kind']=='wheel' and w['trusted'] is True and w['delta']>0 and w['read']==0 and w['enabled'] is True and
                        e['kind']=='scroll' and e['trusted'] is True and before['at']<=w['at']<=e['at']<=after['at'] and
                        e['top']>0 and e['hit']==hashes[1] and e['enabled'] is True and e['loading'] is False and
                        e['guarded'] is False and e['read']==0 for i,w in enumerate(events) for e in events[i+1:]),
                    'missing real wheel scroll and local read transition')
            start=detail['start']; marks=result['mark_read_responses']
            require(type(start) is int and 0<=start<len(marks) and receipt in marks[start:] and
                    not any(first in r['request_hashes']+r['response_hashes'] for r in marks[:start]) and
                    receipt['label']==label and receipt['status']==200 and receipt['response_code']==1 and
                    first in receipt['request_hashes'] and first in receipt['response_hashes'] and
                    detail['server']==dict(url=f"/reader/feed/{case['feed_id']}?page=1&order=newest&read_filter=all",
                         status=200,rows=[[h,int(i<2)] for i,h in enumerate(hashes[:6])]),'missing wheel mark receipt or readback')
        if name in (rebuild_check,keyboard_check):
            keyboard=name==keyboard_check
            case=next(s for s in result['scenarios'] if s['label']==label)
            hashes=case['hashes']; first_index=2 if keyboard else 0
            first,target=hashes[first_index],hashes[3 if keyboard else 4]
            trace,move,receipt=(detail[k] for k in ('trace','move','receipt'))
            before,after,events,inputs=(trace[k] for k in ('before','after','events','inputs'))
            start=move['start']; pos=move['eventCount']
            def selected(s):
                return (s['active']==target and 'NB-layout-list' in s['layout'].split() and s['view']=='text' and
                        all(s[k] is True for k in ('selected','sameStory','sameUnread','enabled','eligible')) and
                        s['loading'] is False and s['guard'] is False)
            require(detail['first']==first and detail['target']==target and trace['selections']==[] and
                    all(selected(s) for s in (before,start,after)) and before['rebuilt'] is False and
                    before['read']==start['read']==0 and before['dom'] is start['dom'] is False and
                    0<=before['at']<=start['at']<=after['at'] and type(pos) is int and 0<=pos<len(events),
                    'selected scroll fixture, eligibility or prestate missing')
            reached=[e for e in events[pos:] if selected(e) and e['trusted'] is True and
                     e['top']!=start['top'] and e['top']!=e['baseline'] and e['hit'] in hashes[first_index+1:] and
                     e['read']==0 and e['dom'] is False and start['at']<=e['at']<=after['at']]
            marks=result['mark_read_responses']; mark_start=detail['start']
            require(type(mark_start) is int and 0<=mark_start<=len(marks) and
                    not any(first in r['request_hashes']+r['response_hashes'] for r in marks[:mark_start]),
                    'selected scroll has an earlier receipt')
            if keyboard:
                require(start['body'] is True and start['vertical']=='scroll' and move['amount']>0 and
                        start['rebuilt'] is after['rebuilt'] is False and after['top']>start['top'] and len(inputs)==1,
                        'keyboard scroll must start on BODY with an unchanged selected row')
                key=inputs[0]
                require(key['type']=='keydown' and key['key']=='ArrowDown' and
                        all(key[k] is True for k in ('trusted','body','handled')) and
                        any(e['top']>start['top'] and start['at']<=key['at']<e['at'] for e in reached) and
                        after['read']==1 and after['dom'] is True and receipt in marks[mark_start:] and
                        receipt['label']==label and receipt['status']==200 and receipt['response_code']==1 and
                        first in receipt['request_hashes'] and first in receipt['response_hashes'],
                        'missing trusted BODY scroll, read transition or fresh receipt')
            else:
                require(before['width']==390 and before['phone'] is True and start['width']==after['width']==650 and
                        start['phone'] is after['phone'] is False and start['rebuilt'] is after['rebuilt'] is True and
                        inputs==[] and abs(move['amount'])>=16 and move['end']==start['top']+move['amount'] and
                        any(e['rebuilt'] is True and e['width']==650 and e['top']==move['end'] and
                            start['at']<=move['at']<=e['at'] for e in reached) and
                        after['read']==0 and after['dom'] is False and receipt is None and
                        not any(first in r['request_hashes']+r['response_hashes'] for r in marks),
                        'missing post-rebuild move without input or unread state changed')
            values=[1,1,1,1,0,0] if keyboard else [0,1,1,1,1,0]
            require(detail['server']==dict(url=f"/reader/feed/{case['feed_id']}?page=1&order=newest&read_filter=all",
                        status=200,rows=[[h,v] for h,v in zip(hashes[:6],values)]),'selected scroll readback mismatch')
        if 'same-screen read/unread' in name:
            dot=next(d for d in result['dot'] if d['id']==ids[0])
            require(all(detail[k]==dot[k] for k in ('shot','dotState','dotPx','readPx','dotDist','readDist')),'dot evidence')
        if 'visible More sheet exposes' in name: require(detail==result['sheet800'],'menu evidence')
        if 'same character and safe offset' in name:
            require(detail==dict(id=ids[0],anchor=frames[label,name.split()[1]]['before']['anchor']),'resize assertion')
        if '750->800->750' in name: require([detail[k]['frame'] for k in ('r750a','r800','r750b')]==ids,'round trip')
        if 'unobstructed touch area' in name:
            require(controls_ok(detail),'original hit gate')
            for i,key in enumerate(('back','next')):
                b=detail[key]; x,y=b['left'],b['top']
                require(by_id[ids[0]]['actions'][i]==[x,y,x+b['width'],y+b['height']],'tap frame')
        if 'visible More + layout toggle' in name or '1200px visible More button' in name:
            frame=by_id[ids[0]]
            for k,box in [('more',detail.get('moreBox800') or detail.get('moreBox1200')),('toggle',detail.get('layoutToggleBox800'))]:
                if k=='toggle' and frame['viewport'][2]==1200: continue
                require(frame[k]==[box['x'],box['y'],box['x']+box['width'],box['y']+box['height']]
                        and intersect(frame[k],frame['viewport'])==frame[k],'menu trigger frame')
        if 'browser JSON matches' in name: require(detail['runIdentity']==result['run_identity'],'nested check identity')
        if 'after reload matches' in name or 'before open matches' in name:
            expected={h:1 for h in detail['expectedRead']}; expected.update({h:0 for h in detail['expectedUnread']})
            require(expected==detail['state'] and not any(detail[k] for k in ('missing','clickedWrong','unclickedWrong')),'read assertion')
            if 'before open' in name:
                hashes=next(c['hashes'] for c in result['scenarios'] if c['label']==label)
                require(expected==dict.fromkeys(hashes[:6],0),'initial unread fixture')
        if 'keyboard back' in name:
            require(detail['st']['active_element']['story_hash']==by_id[ids[0]]['focus'][1] and
                    detail['st']['active_element']['tag']=='A' and abs(detail['a2']['scrollTop']-detail['a2back']['scrollTop'])<=2,
                    'keyboard return frame')
        if 'touch text-mode open' in name:
            before, opened, frame = detail['a1'], detail['open1'], by_id[ids[0]]
            require(before['hash']==opened['selected_hash']==frame['active'] and
                    all(before[k] is True for k in ('safe','rowVisible','titleHit')) and
                    before['scrollerTop']-1<=before['rowTop']<before['rowBottom']<=before['safeBottom']+1 and
                    max(abs(before['scrollTop']-v) for v in (opened['scroll_top'],frame['scrollTop']))<=2,
                    'touch open scroll anchor')
    require(not required,'missing required checks')


def verify_frames(result,evidence):
    cases={c['label']:c for c in result['scenarios']}
    spec={}
    for file in REQUIRED_SCREENSHOTS:
        stage=file[:-4]; label=stage.split('-')[0]; index=1; width=390; mode=''
        if '-text-back' in stage: mode='row'
        if stage.endswith('-text-open'): mode='article'
        if file=='list-text-open.png': stage='source'; index=5
        if stage.startswith('paginate-'): label=stage.replace('-','_')
        if 'paginate' in stage: index=6; mode='article'
        if '-800' in stage: width=800; index=1 if 'grid' in stage else 6
        if '1200' in stage: width=1200; index=2
        if '-resize-' in stage:
            stage=stage.split('-')[2]; mode='resize'; width=800 if stage=='wide' else 750
            index=2 if label=='list' else 4
        spec[label,stage]=(file,index,width,mode)
    for label,index in [('list',2),('magazine',4)]:
        spec[label,'headline']=(None,index,750,'title')
        for stage in ('rapid','late'): spec[label,stage]=(None,index,750,'resize')
    for label in ('paginate_ok','paginate_cancel'): spec[label,'source']=(None,5,390,'article')
    for label in ('list','magazine','rtl'): spec[label,'layout']=(None,1,390,'')
    for label in ('list','magazine'):
        for stage,index in [('back-Enter',2),('back-Space',2),('next',4),('next-back',4),('tap-next',3),('tap-back',4)]:
            spec[label,stage]=(None,index,390,'')
    for stage,index in [('focus-mode',1),('touch-open',1),('space-next',5),('jk',6)]:
        spec['list',stage]=(None,index,390,'article' if stage=='touch-open' else '')
    for stage,index in [('shortcut-h',6),('shortcut-l',6),('popover-list',1)]: spec['list',stage]=(None,index,800,'')
    for stage in ('eighth','tap-back'): spec['paginate_ok',stage]=(None,7,390,'')
    spec['list','more-trigger']=(None,6,800,'')
    spec['list','split-trigger']=(None,1,1200,'')
    require(len(spec)==61 and len(result['frames'])==len(spec) and
            {str(p.relative_to(evidence)) for p in evidence.rglob('*') if p.suffix.lower()=='.png'}==set(REQUIRED_SCREENSHOTS),'27 PNG scope')
    anchors={}; seen=set()
    for item in result['frames']:
        require(set(item)=={'id','meta','before','after','probe'},'frame keys')
        m=item['meta']; frame=item['before']; probe=item['probe']; label=m['label']; stage=m['stage']; case=cases[label]
        file,index,width,mode=spec.pop((label,stage)); h=case['hashes'][index]
        raw=(evidence/file).read_bytes() if file else None
        if file: require(not (evidence/file).is_symlink() and raw[16:24]==struct.pack('>II',width,844),'PNG dimensions')
        timing={k:m[k] for k in ('stable','quietMs','elapsedMs')}
        require(all(type(x) is int for x in timing.values()) and m['stable']>=3 and 160<=m['quietMs']<=m['elapsedMs'] and
                m['elapsedMs']>=(1300 if mode=='resize' else 300),'unstable frame')
        require(m==dict(label=label,stage=stage,file=file,mode=mode,feed_id=case['feed_id'],hash=h,sha256=digest(raw) if file else None,**timing),'frame binding')
        require(item['id']==sample_digest([m,frame,probe]) and
                item['id'] not in seen and item['after']==frame,'changed or duplicate sample')
        seen.add(item['id'])
        expected=set('viewport feed layout direction view selected active detail row target scroller client scrollTop scrollHeight clientHeight rail bar feedbar sheet more toggle actions dark focus pending'.split())
        if mode: expected.update(('ask','safe','blocks','inventory','paging','scrollClips','domRows'))
        if mode in ('resize','title'): expected.update(('anchor','cycle'))
        require(set(frame)==expected and frame['row']==h and frame['feed']==case['feed_id'] and frame['viewport']==[0,0,width,844]
                and frame['direction']==('rtl' if label=='rtl' else 'ltr') and not frame['pending'],'frame context')
        if mode:
            verify_geometry(frame,m,probe,case)
            negative_cases(frame,m,probe,case,[n for n in result['negatives'] if n['id']==item['id']])
        else:
            require(probe is None,'unexpected focus probe')
            if 'grid' in stage: require(frame['layout']=='NB-layout-grid' and frame['selected']==[],'grid')
            if 'dot' in stage:
                dots=[d for d in result['dot'] if d['id']==item['id']]
                require(frame['dark'] is stage.endswith('dark') and frame['selected']==[] and len(dots)==1 and
                        dots[0]['label']+'-'+dots[0]['theme']==stage and dots[0]['dotState']['read']['row']['hash']==h and
                        dots[0]['dotState']['unread']['row']['hash']==case['hashes'][0] and dots[0]['dotDist']>=35 and dots[0]['readDist']<=12,'theme')
            if stage=='list-more-800':
                box=result['sheet800']['box']; x,y=box['x'],box['y']
                require(result['sheet800']['frame']==item['id'] and frame['sheet']==[x,y,x+box['width'],y+box['height']],'wrong sheet')
            if stage.startswith('back-'):
                require(frame['focus']==['A',h,False] and not frame['selected'] and not frame['detail'],'keyboard return')
            elif stage in ('layout','next-back','focus-mode','popover-list'):
                require(frame['layout']=='NB-layout-'+('magazine' if label=='magazine' else 'list') and
                        frame['view']=='text' and not frame['selected'],'returned layout')
            elif index>=2:
                require(frame['active']==h and frame['selected']==[h] and
                        frame['view']==('feed' if 'feed' in stage or stage=='shortcut-h' else 'text'),'view/hash')
                if stage=='space-next': require(frame['focus']==['BUTTON',h,True],'Space focus')
        if stage=='source' or file in ('list-paginate-success.png','paginate-ok.png','paginate-cancel.png'):
            gate=next(g for g in result['page2_gates'] if g['label']==label)
            if stage=='source':
                require(gate['source_frame']==item['id'] and gate['before']['hash']==h,'source')
            else:
                after=gate['after']
                require(gate['after_frame']==item['id'] and gate['source_frame'] in seen and after['hash']==h and
                        frame['focus']==[after['tag'],after['focus'],after['bar']] and not after['pending'],'gate focus')
                for p in frame['paging']:
                    control=after['controls'][p['name']]; x=control['left']; y=control['top']
                    require(p['rect']==[x,y,x+control['width'],y+control['height']] and
                            p['focused'] is control['focused'] and controls_ok(after['controls']),'gate controls')
        if mode=='resize': anchors.setdefault(label,[]).append((stage,frame))
    require(not spec and len(result['negatives'])==8 and len(result['dot'])==6 and [(l['label'],l['stage']) for l in result['late']]==
            [(l,s) for l in ('list','magazine') for s in ('rapid','late')],'missing stage')
    for late in result['late']:
        rows=anchors[late['label']]; first=rows[0][1]; ref=first['anchor']
        require([s for s,_ in rows]==['before','wide','return','rapid','late'] and all(same_position(first,r) for _,r in rows)
                and abs(rows[2][1]['scrollTop']-first['scrollTop'])<=2,'changed body position')
        gens=[r['cycle']['generation'] for _,r in rows]
        require(gens==sorted(set(gens)) and gens[2]<late['wide']<gens[3] and gens[3]==late['generation'],'stale resize generation')
        rapid=late['stage']=='rapid'; final=rows[3 if rapid else 4][1]
        require(late['pending'] is rapid and late['locked'] is (not rapid) and (1000 if rapid else 160)<=late['elapsed']<7000 and
                late['frozen']=={k:ref[k] for k in ('hash','text','block','offset','y')} and
                any(f['id']==late['frame'] and f['before']==final for f in result['frames']),'late reflow phase')
        before=late['before']; displaced=late['displaced']; restored=final['anchor']; delta=displaced['line'][1]-before['line'][1]
        require(abs(delta-96)<=1 and before['scroll']==displaced['scroll'] and
                abs(late['compensation']-delta)<=2 and late['compensation']==final['scrollTop']-displaced['scroll'] and
                all(abs(x-y-d)<=1 and abs(z-y)<=2 for x,y,z,d in zip(rect(displaced['line']),rect(before['line']),
                    restored['rect'],[0,delta,0,delta])) and
                all(abs(x-y-d)<=1 and abs(z-y)<=2 for x,y,z,d in zip(rect(displaced['glyph']),rect(before['glyph']),
                    restored['glyph'],[0,delta,0,delta])),'missing measured compensation')
        if not rapid: require(before['scroll']==rows[3][1]['scrollTop'] and before['glyph']==rows[3][1]['anchor']['glyph'],'late baseline')
        # Hold every visible-line claim constant. Rev8 must still fail.
        require(not same_position(dict(first,scrollTop=108),dict(first,scrollTop=3205)), 'Rev8 false positive')


def verify_scenario_records(scenarios, evidence, errors):
    if [s['label'] for s in scenarios] != EXPECTED_FEED_LABELS or len({s['feed_id'] for s in scenarios}) != 5:
        errors.append('incomplete_scenarios')
    for case in scenarios:
        label = case['label']
        if label not in EXPECTED_FEED_LABELS:
            errors.append('invalid_label')
            continue
        if case.get('ok') is not True:
            name = f'failure-{label}.png'
            errors.append('scenario_failed:' + label)
            if case.get('failure_shot') != name: errors.append('missing_failure_record:' + label)
            check_png(evidence / name, errors)
        elif any(k in case for k in ('ask_failure','text_failure','failure_shot','screenshot_error','error')):
            errors.append('contradictory_scenario_failure:'+label)


def verify_scenarios(result, evidence, errors):
    scenarios = result['scenarios']
    verify_scenario_records(scenarios, evidence, errors)
    for case in scenarios:
        label = case['label']
        if label not in EXPECTED_FEED_LABELS:
            continue
        assets = [a for a in result['assets'] if a['label'] == label]
        required = {'js/common.js','css/common.css'}
        if label == 'rtl': required.add('css/rtl.css')
        if (len(assets) != 1 or assets[0].get('ok') is not True or
            {b['name'] for b in assets[0]['bundles'] if b['ok'] and b['matches'] and b['status']==200} != required or
            len([f for f in assets[0]['icon_fetches'] if f['ok'] and f['matches'] and f['status']==200]) != 2):
            errors.append('invalid_assets:' + label)
        if assets:
            t = assets[0].get('typography') or {}
            language, direction = ('ar','rtl') if label == 'rtl' else ('zh-Hans','ltr')
            if (t.get('ok') is not True or t.get('status') != 200 or t.get('catalog_status') != 200 or
                any(t.get(k) != language for k in ('lang','preference','language','detected','resolved','catalog_language')) or
                language not in t.get('registered',[]) or t.get('code') != 1 or
                not re.fullmatch(r'/jsi18n/'+language+r'/[a-f0-9]{16}/',t.get('catalog','')) or
                t.get('dir') != direction or t.get('direction') != direction or
                not any(re.search('Noto.*CJK',f['familyName'],re.I) and f['glyphCount']>1 for f in t.get('fonts',[]))):
                errors.append('invalid_typography:'+label)
            if label=='rtl' and not any(re.fullmatch(r'/rtl/common/[a-f0-9]{16}\.css',url) for url in assets[0]['static_css']):
                errors.append('missing_mirrored_css')
        if not case.get('media') or any(i['status'] != 200 or i['url'].startswith('/media//') for i in case['media']):
            errors.append('invalid_media:'+label)
        if label in EXPECTED_PAGE2_LABELS:
            matches = [g for g in result['page2_gates'] if g['label'] == label]
            try:
                valid = len(matches) == 1 and gate_ok(matches[0], case)
            except (KeyError, TypeError, ValueError):
                valid = False
            if not valid: errors.append('invalid_page2_gate:' + label)
    media = {i['url'] for s in scenarios for i in s.get('media',[]) if i['status']==200}
    if '/media/img/icons/nouns/nav-left.svg' not in media or not any(p.startswith('/media/embed/') for p in media):
        errors.append('missing_image_routes')
    sheet = result.get('sheet800') or {}
    box = sheet.get('box')
    if (not box or box != sheet.get('previous') or sheet['sheetFeedVisible800'] < 1 or
        not (box['width'] > 1 and box['height'] > 1 and min(box['x'],box['y']) >= -0.5 and
             box['x'] + box['width'] <= 801 and box['y'] + box['height'] <= 845)):
        errors.append('bad_settled_sheet_800')
    rtl = result.get('rtl') or {}
    if (rtl.get('dir') != 'rtl' or not rtl.get('drawer') or rtl['drawer']['x'] < rtl['open']['viewport']['w'] or
        not controls_ok(rtl['open']['controls'])):
        errors.append('bad_rtl_drawer_or_controls')
    trace = result.get('magazine_return') or {}
    mag = next((s for s in scenarios if s['label']=='magazine'),None)
    if (not mag or trace.get('ok') is not True or trace['restored']['hash'] != mag['hashes'][4] or
        not trace['restored']['titleHit'] or not trace['restored']['safe'] or not trace['restored']['rowVisible'] or
        not all(trace['immediate'][k] for k in ('titleHit','safe','rowVisible')) or
        any(abs(trace['immediate'][k]-trace['restored'][k]) > 2 for k in ('rowTop','rowBottom','scrollerTop')) or
        trace['afterNext']['selected_hash'] != mag['hashes'][4] or trace['nextCard']['hash'] != mag['hashes'][4] or
        abs(trace['restored']['scrollTop'] - trace['afterNext']['scroll_top']) > 80 or
        abs(trace['restored']['scrollTop'] - trace['immediate']['scrollTop']) > 2 or
        not controls_ok(trace['afterNext']['controls']) or max(trace['nextOffset']['error'],trace['backOffset']['error']) > 2):
        errors.append('bad_magazine_return')
    tap = result.get('pagination_touch') or {}
    pag = next((s for s in scenarios if s['label']=='paginate_ok'),None)
    if (not pag or tap.get('ok') is not True or tap['from'] != pag['hashes'][6] or tap['target'] != pag['hashes'][7] or
        tap['mark_code'] != 1 or not controls_ok(tap['controls'])):
        errors.append('missing_pagination_touch')
    require([g['label'] for g in result['page2_gates']]==EXPECTED_PAGE2_LABELS and
            [a['label'] for a in result['assets']]==EXPECTED_FEED_LABELS and
            [f['label'] for f in result['feeds']]==EXPECTED_FEED_LABELS[:-1],'unexpected gate/asset/feed')
    for case in scenarios:
        label=case['label']; feed=case['feed_id']
        hashes=[f'{feed}:'+hashlib.sha1(f'rc2-{PREFIX[label]}-{i:02d}'.encode()).hexdigest()[:6] for i in range(1,17)]
        require(type(feed) is int and feed>0 and case['hashes']==hashes,'fixture identity')
        dates={}
        for r in result['feed_responses']:
            if r['label']!=label or r['feed_id']!=feed or r['status']!=200: continue
            for s in r['stories']:
                key=s['story_hash']; stamp=s['timestamp']
                require(type(stamp) is int and key in hashes and dates.setdefault(key,stamp)==stamp,'feed timestamp')
        require(case['timestamps']==dates and set(hashes[:6])<=dates.keys() and
                len({stamp+60*hashes.index(k) for k,stamp in dates.items()})==1 and
                result['started_at'][:10]<=case['day']<=result['finished_at'][:10],'fixture clock')
        clicked={'list':range(7),'magazine':range(1,5),'paginate_ok':range(8),'paginate_cancel':range(7),'rtl':[1]}[label]
        expected={h:int(i in clicked) for i,h in enumerate(hashes[:12 if label in EXPECTED_PAGE2_LABELS else 6])}
        records=next((s for s in result['feeds'] if s['label']==label),result['rtl'])
        server=records[{'list':'serverList','magazine':'serverMag'}.get(label,'server')]
        require(server['serverFeed']['state']==expected and server['state']=={h:bool(v) for h,v in expected.items()} and
                not any(server[k] for k in ('clickedWrong','unclickedWrong','missingResponses')),'read state')
        for i in clicked:
            require(any(r['label']==label and r['status']==200 and r['response_code']==1 and
                        hashes[i] in r['request_hashes']+r['response_hashes'] for r in result['mark_read_responses']),'missing code-1 receipt')
    verify_frames(result,evidence)
    verify_checks(result)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--evidence-dir", default=os.environ.get("RC2_ASTRA_EVIDENCE_DIR", "/tmp/rc2-astra-evidence"))
    args = parser.parse_args()
    evidence = pathlib.Path(args.evidence_dir)
    errors = []
    if not evidence.is_dir():
        errors.append("missing_evidence_dir")
        print(json.dumps({"ok": False, "errors": errors}, indent=2, sort_keys=True))
        return 1

    run_id = os.environ.get("GITHUB_RUN_ID") or os.environ.get("RC2_ASTRA_RUN_ID", "")
    run_attempt = os.environ.get("GITHUB_RUN_ATTEMPT") or os.environ.get("RC2_ASTRA_RUN_ATTEMPT", "")
    event_sha = os.environ.get("RC2_ASTRA_EVENT_SHA", "")
    ref = os.environ.get("RC2_ASTRA_REF", "")

    identity = load_json(evidence / "run-identity.json", errors, "run-identity.json")
    if identity is not None:
        if identity.get("ok") is not True:
            errors.append("run_identity_not_ok")
        for key, expected in (("run_id", run_id), ("run_attempt", run_attempt), ("event_sha", event_sha), ("ref", ref)):
            if str(identity.get(key, "")) != str(expected):
                errors.append("run_identity_mismatch:%s" % key)

    skipped = os.environ.get('BOUNDARY_OUTCOME') == 'skipped'
    never_created = skipped and os.environ.get('PREPARE_OUTCOME') == 'skipped'
    host = load_json(evidence / 'host-cleanup.json', errors, 'host-cleanup.json')
    host_ok = cleanup_ok(host, 'host', never_created)
    if not host_ok: errors.append('cleanup_failed:host')
    if load_json(evidence / 'log-cleanup.json', errors, 'log-cleanup.json') != {'ok':True,'remaining_paths':0}:
        errors.append('cleanup_failed:raw_logs')
    deps = load_json(evidence / 'dependencies.json', errors, 'dependencies.json') or {}
    if not dependencies_ok(deps,run_id,run_attempt): errors.append('failed:dependencies.json')
    if not re.fullmatch('[a-f0-9]{64}',deps.get('font_sha256','')): errors.append('missing_font_digest')
    for name in ('format-contract.json','cleanup-contract.json'):
        if (load_json(evidence / name, errors, name) or {}).get('ok') is not True: errors.append('failed:'+name)
    if skipped:
        # A clean pre-start failure is still a failed run. Do not invent a boundary
        # cleanup, zero process observation, browser results or sanitized logs.
        if (evidence / 'boundary-cleanup.json').exists() or (evidence / 'rc2-astra-mobile-reader.json').exists():
            errors.append('contradictory_boundary_evidence')
        payload = dict(schema='rc2-astra.evidence_verification.v1',ok=False,browser='NOT_RUN',
                       host_cleanup=(host['state'] if host_ok else 'unknown'),boundary_cleanup='not_started',
                       errors=errors+['boundary_skipped'],screenshots_required=REQUIRED_SCREENSHOTS)
        (evidence / 'evidence-verification.json').write_text(json.dumps(payload,indent=2)+'\n')
        print(json.dumps(payload))
        return 1

    browser_evidence = 'missing_or_invalid'
    result = load_json(evidence / "rc2-astra-mobile-reader.json", errors, "rc2-astra-mobile-reader.json")
    if result is not None:
        try:
            count = len(errors)
            if result.get('schema') != 'rc2-astra.mobile_reader_behavior.v1':
                errors.append('browser_result_bad_schema')
            require(result.get('schema')=='rc2-astra.mobile_reader_behavior.v1' and set(result)==BROWSER_FIELDS and
                    all(isinstance(result[k],list) for k in BROWSER_LIST_FIELDS) and
                    all(result[k] is None or isinstance(result[k],dict) for k in BROWSER_SECTION_FIELDS) and
                    all(type(result[k]) is int and result[k]>=0 for k in ('passed','failed')),
                    'unknown/missing evidence or invalid field type')
            for key, expected in (('run_id',run_id), ('run_attempt',run_attempt), ('event_sha',event_sha), ('ref',ref)):
                if str(result[key]) != str(expected):
                    errors.append('browser_result_mismatch:'+key)
            failed_check = any(c.get('pass') is not True and not c.get('optional') for c in result['checks'])
            if result['failed'] != 0:
                errors.append('browser_result_failed:%r' % result['failed'])
            if not result['checks'] or failed_check:
                errors.append('missing_or_failed_browser_checks')
            if result['external_requests']:
                errors.append('browser_result_external_requests')
            if result['unexpected_failures'] or result['failures']:
                errors.append('browser_result_unexpected_failures')
            for label in EXPECTED_FEED_LABELS:
                if not any(r.get('label')==label and r.get('status')==200 and r.get('response_code')==1
                           for r in result['mark_read_responses']):
                    errors.append('missing_mark_read_code1:'+label)
                if not any(r.get('label')==label and r.get('status')==200 and r.get('stories')
                           for r in result['feed_responses']):
                    errors.append('missing_feed_response:'+label)
            post=load_json(evidence/'run-identity-check.json',errors,'run-identity-check.json')
            require(identity_ok(identity,post,result),'identity mismatch')
            if (result['failed'] != 0 or result['failures'] or result['unexpected_failures'] or
                    result['external_requests'] or failed_check):
                browser_evidence = 'partial_failure'
                errors.append('browser_evidence_partial_failure')
                verify_scenario_records(result['scenarios'], evidence, errors)
                for section in BROWSER_SECTION_FIELDS:
                    if result[section] is None:
                        errors.append('browser_section_not_recorded:'+section)
            else:
                browser_evidence = 'incomplete'
                verify_scenarios(result, evidence, errors)
                browser_evidence = 'complete' if len(errors)==count else 'incomplete'
        except (KeyError, TypeError, ValueError, OSError, IndexError, StopIteration, OverflowError, AttributeError) as error:
            errors.append('bad_scenario_evidence:' + type(error).__name__ + (':'+str(error) if type(error) is ValueError else ''))

    if not cleanup_ok(load_json(evidence / 'boundary-cleanup.json', errors, 'boundary-cleanup.json'), 'boundary'):
        errors.append('cleanup_failed:boundary')
    for name in ('isolation-preflight.json','isolation-endpoints.json'):
        record = load_json(evidence / name, errors, name) or {}
        if record.get('ok') is not True: errors.append('failed:' + name)
        if name.startswith('isolation-') and (record.get('run_id') != run_id or record.get('run_attempt') != run_attempt or
                record.get('phase') != name[10:-5] or record.get('non_root') is not True):
            errors.append('invalid_isolation:' + name)

    startup = load_json(evidence / "server-startup.json", errors, "server-startup.json")
    if startup is not None:
        if (startup.get("ok") is not True or startup.get('stage') != 'health' or startup.get('health') != '1'
                or startup.get('exit_code') != '0' or not str(startup.get('pid','')).isdigit()
                or int(startup['pid']) <= 0 or startup.get('run_id') != run_id):
            errors.append("server_startup_not_ok")
        if startup.get('test_rc') != '0':
            errors.append('browser_test_exit_nonzero_or_missing')
        if startup.get("status_parse_errors"):
            errors.append("server_startup_status_parse_errors")
        if startup.get("log_present") is not True:
            errors.append("server_startup_log_missing")

    sanitize = load_json(evidence / "log-sanitization.json", errors, "log-sanitization.json")
    if sanitize is not None:
        if sanitize.get("ok") is not True:
            errors.append("log_sanitization_not_ok")
        if sanitize.get("failures"):
            errors.append("log_sanitization_failures")
        logs = sanitize.get("logs") or []
        if len(logs) < 6 or any(entry.get("present") is not True for entry in logs):
            errors.append("missing_sanitized_logs")
        test_stdout = sanitize.get("test_stdout") or {}
        if test_stdout.get("present") is not True:
            errors.append("missing_sanitized_test_stdout")
        for name in ('app.log','boundary.log','postgres.log','prep.log','redis.log','server.log','test-stdout.log'):
            path = evidence / name
            rows = [item for item in logs + [test_stdout] if pathlib.Path(item.get('output','')).name == name]
            if len(rows) != 1 or not path.is_file() or path.is_symlink() or rows[0].get('bytes') != path.stat().st_size:
                errors.append('invalid_log:' + name)

    for name in REQUIRED_SCREENSHOTS:
        check_png(evidence / name, errors)

    if (evidence / "log-sanitization-error.json").exists():
        errors.append("log_sanitization_error_marker_present")

    payload = {"schema": "rc2-astra.evidence_verification.v1", "ok": not errors, "errors": errors,
               "browser_evidence": browser_evidence, "screenshots_required": REQUIRED_SCREENSHOTS}
    (evidence / "evidence-verification.json").write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0 if not errors else 1


if __name__ == "__main__":
    if sys.argv[1:] == ['--cleanup-contract']:
        raise SystemExit(cleanup_contract())
    raise SystemExit(main())
