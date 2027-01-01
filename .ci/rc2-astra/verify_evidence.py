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
BROWSER_LIST_FIELDS = set('checks failures external_requests mark_read_responses feed_responses page2_gates frames late negatives scenarios assets dot feeds edge_swipe unexpected_failures synthetic_http'.split())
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
    if path.is_symlink():
        errors.append("unsafe_screenshot:%s" % path.name)
        return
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
    elif len(raw) >= 24:
        width, height = struct.unpack('>II', raw[16:24])
        if width <= 0 or height <= 0 or width > 20000 or height > 20000:
            errors.append("invalid_png_dimensions:%s" % path.name)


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
    if kind=='date': return ('昨天，' if days else '')+clock
    if rtl:
        # RTL has no product ar catalog; the workflow explicitly pins the
        # server fallback LANGUAGE_CODE=zh-hans and the behavior evidence
        # binds the actual published prefix to that configuration.
        months='يناير فبراير مارس أبريل مايو يونيو يوليو أغسطس سبتمبر أكتوبر نوفمبر ديسمبر'.split()
        return ('昨天，' if days else '今天，')+f'{date.day} {months[date.month-1]} {date.year} {clock}'
    return ('昨天，' if days else '今天，')+f'{date.year}年{date.month}月{date.day}日 {clock}'


def visible_toolbar_rect(r):
    if r is None:
        return False
    rect(r)
    return r[3] - r[1] > 1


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
        require(frame['selected']==[] and frame['detail'] is None and bar is None and
                visible_toolbar_rect(frame['feedbar']),'wrong returned row')
        require(frame['focus'] in (['BODY',None,False],['A',h,False]),'unexpected return focus')
        required={'title','preview','date'}
    else:
        require(frame['active']==frame['detail']==h and frame['selected']==[h] and
                (view[2]>768)==(bar is None), 'wrong selected article/chrome')
        if view[2] > 768:
            require(visible_toolbar_rect(frame['feedbar']), 'wrong selected article/chrome')
        else:
            require(frame['feedbar'] is None, 'wrong selected article/chrome')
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


def event_page_number(event):
    try:
        parsed=urlsplit(event.get('url') or '')
        return int(parse_qs(parsed.query).get('page',['1'])[0])
    except (TypeError, ValueError):
        return None


def is_feed_event(event, feed_id):
    try:
        parsed=urlsplit(event.get('url') or '')
    except ValueError:
        return False
    return (not parsed.scheme and not parsed.netloc and
            parsed.path in (f'/reader/feed/{feed_id}', f'/reader/feed/{feed_id}/'))


def verify_refresh_phase(phase, feed_id, hashes, require_refresh):
    selected=hashes[2]; unread=hashes[7:12]
    require(phase['kind']==('force_feed_refresh' if require_refresh else 'reload_feed'), 'phase kind')
    require(type(phase['mark_start']) is int and phase['mark_start']>=0, 'phase mark start')
    conv=phase['converged']
    require(conv.get('timeout') is not True and conv['opening_feed'] is False and
            conv['opening_story'] is False and conv['inline_pending'] is False and
            conv['stories']>=12 and conv['dom_rows']>=12 and conv['active']==selected and
            conv['active_selected'] is True and conv['selected_count']==1 and
            type(conv.get('waited_ms')) is int and type(conv.get('quiet_ms')) is int and
            conv['quiet_ms']>=450, 'refresh convergence')
    state=phase['state']
    require(state['feed']==feed_id and state['viewport']=={'w':1200,'h':844} and
            'NB-layout-split' in state['layout'].split() and state['view']=='text' and
            state['active']==selected and state['active_selected'] is True and
            state['selected_count']==1 and state['story_count']>=12 and state['dom_rows']>=12 and
            state['opening_feed'] is False and state['opening_story'] is False and
            state['inline_pending'] is False, 'refresh state')
    for h in hashes[:6]+[hashes[6]]:
        require(state['rows'][h]['in_collection'] is True and state['rows'][h]['in_dom'] is True and
                state['rows'][h]['model_read']==1 and state['rows'][h]['dom_read'] is True,
                'refresh read rows')
    require(state['rows'][selected]['dom_selected'] is True, 'refresh selection DOM')
    for h in unread:
        row=state['rows'][h]
        require(row['in_collection'] is True and row['in_dom'] is True and
                row['model_read']==0 and row['dom_read'] is False and row['dom_selected'] is False,
                'refresh unread model/DOM')
    require(len(phase['targets'])==5 and [t['hash'] for t in phase['targets']]==unread, 'refresh target set')
    for t in phase['targets']:
        require(t['in_collection'] is True and t['in_dom'] is True and t['model_read']==0 and
                t['dom_read'] is False and t['mark_requests']==[] and t['mark_responses']==[] and
                t['receipts']==[], 'refresh target request/receipt')
    events=phase['events']
    for e in events:
        if e['kind'] in ('request','response') and (e['url'] or '').startswith('/reader/mark_story_hashes_as_read'):
            seen=(e.get('post_hashes') or [])+(e.get('response_hashes') or [])
            require(not any(h in seen for h in unread), 'refresh unread mark-read event')
            if e['kind']=='response':
                require(e['status']==200 and e.get('code')==1, 'refresh unexpected mark receipt')
    conv=phase['converged']
    require(type(conv.get('generation')) is int and type(conv.get('feed_open_token')) is int and
            conv['generation']==conv['feed_open_token'] and
            state.get('generation')==conv['generation'] and
            state.get('feed_open_token')==conv['feed_open_token'] and
            state.get('feed_open_state') and
            state['feed_open_state'].get('token')==conv['feed_open_token'],
            'refresh generation identity')
    feed_events=[e for e in events if is_feed_event(e, feed_id)]
    requests=[e for e in feed_events if e['kind']=='request']
    responses=[e for e in feed_events if e['kind']=='response']
    require(len(requests)+len(responses)==len(feed_events), 'refresh feed event kinds')
    before_pages=phase.get('pages_before')
    restore_pages=phase.get('restore_pages')
    require(before_pages and type(restore_pages) is int and phase.get('target_page')==2 and
            type(before_pages.get('page')) is int and before_pages['page']>=2 and
            before_pages.get('no_more_stories') is True and
            before_pages.get('story_count',0)>=12 and before_pages.get('dom_rows',0)>=12 and
            restore_pages==before_pages['page'] and state['page']==before_pages['page'] and
            state['story_count']==before_pages['story_count'] and
            state['dom_rows']==before_pages['dom_rows'] and
            state['no_more_stories'] is True, 'refresh restored page count')
    expected_pages=list(range(1,restore_pages+1))
    def single_page(event):
        try:
            parsed=urlsplit(event.get('url') or '')
            pages=parse_qs(parsed.query,keep_blank_values=True).get('page',[])
            return int(pages[0]) if len(pages)==1 and pages[0].isdigit() and int(pages[0])>0 else None
        except (TypeError,ValueError):
            return None
    request_pages=[single_page(e) for e in requests]
    response_pages=[single_page(e) for e in responses]
    require(len(requests)==len(expected_pages) and len(responses)==len(expected_pages) and
            request_pages==expected_pages and response_pages==expected_pages,
            'refresh exact ordered pagination page lists')
    require(all(e.get('method')=='GET' for e in requests+responses) and
            all(e.get('status')==200 for e in responses),
            'refresh pagination methods and statuses')
    previous_seq=-1
    for i,page_no in enumerate(expected_pages):
        req,res=requests[i],responses[i]
        require(req['kind']=='request' and res['kind']=='response' and
                single_page(req)==single_page(res)==page_no and
                previous_seq < req['seq'] < res['seq'] and
                res.get('request_seq')==req['seq'] and res.get('url')==req.get('url') and
                all(e.get('view_generation')==conv['generation'] and
                    e.get('feed_open_token')==conv['feed_open_token'] and
                    e.get('active_feed')==str(feed_id) for e in (req,res)),
                'refresh pagination linked request/response identity order')
        previous_seq=res['seq']
        for s in res.get('stories') or []:
            if s['story_hash'] in hashes:
                require(s['read_status']==(1 if hashes.index(s['story_hash'])<=6 else 0),
                        'refresh feed response read state')
        require(isinstance(res.get('stories'),list), 'refresh pagination response stories')
    refresh_req=[e for e in events if e['kind']=='request' and (e['url'] or '').startswith('/reader/refresh_feeds')]
    refresh_res=[e for e in events if e['kind']=='response' and (e['url'] or '').startswith('/reader/refresh_feeds')]
    if require_refresh:
        require(len(refresh_req)==1 and len(refresh_res)==1 and refresh_res[0]['status']==200 and
                refresh_req[0]['seq']<refresh_res[0]['seq']<requests[0]['seq'],
                'refresh trigger order')
    else:
        require(not refresh_req and not refresh_res, 'reopen unexpectedly refreshed feeds')
    server=phase['server']
    require(len(server)==2 and server[0]['page']==1 and server[1]['page']==2 and
            server[0]['status']==server[1]['status']==200 and
            server[0]['url']==f'/reader/feed/{feed_id}?page=1&order=newest&read_filter=all' and
            server[1]['url']==f'/reader/feed/{feed_id}?page=2&order=newest&read_filter=all' and
            server[0]['rows']==[[h,1] for h in hashes[:6]] and
            server[1]['rows']==[[hashes[6],1]]+[[h,0] for h in hashes[7:12]],
            'refresh server readback')
    require(2 in expected_pages and all(state['rows'][h]['in_collection'] is True and
            state['rows'][h]['in_dom'] is True for h in hashes[6:12]), 'refresh target page 2')


def verify_explicit_detail(detail, case, result):
    feed_id=case['feed_id']; hashes=case['hashes']; target=hashes[7]; unread=hashes[8:12]
    require(detail['feedId']==feed_id and detail['target']==target and detail['preference']=='newest' and
            detail['feed_row']['visible'] is True and detail['feed_row']['box'] and
            detail['feed_row']['box']['width']>1 and detail['feed_row']['box']['height']>1,
            'explicit open entry')
    conv=detail['converged']
    require(conv.get('timeout') is not True and conv['opening_feed'] is False and
            conv['opening_story'] is False and conv['inline_pending'] is False and
            conv['stories']>=12 and conv['dom_rows']>=12 and conv['active']==target and
            conv['active_selected'] is True and conv['selected_count']==1, 'explicit open convergence')
    state=detail['state']
    require(state['feed']==feed_id and state['viewport']=={'w':1200,'h':844} and
            'NB-layout-split' in state['layout'].split() and state['view']=='text' and
            state['active']==target and state['active_selected'] is True and
            state['selected_count']==1 and state['story_count']>=12 and state['dom_rows']>=12 and
            state['rows'][target]['dom_selected'] is True and state['rows'][target]['model_read']==1 and
            state['rows'][target]['dom_read'] is True, 'explicit open state')
    for h in hashes[:7]:
        require(state['rows'][h]['model_read']==1 and state['rows'][h]['dom_read'] is True,
                'explicit open read rows')
    require(len(detail['remaining_unread'])==4 and
            [t['hash'] for t in detail['remaining_unread']]==unread, 'explicit open unread set')
    for t in detail['remaining_unread']:
        require(t['in_collection'] is True and t['in_dom'] is True and t['model_read']==0 and
                t['dom_read'] is False and t['mark_requests']==[] and t['mark_responses']==[] and
                t['receipts']==[], 'explicit open unread target')
    events=detail['events']
    for e in events:
        if e['kind'] in ('request','response') and (e['url'] or '').startswith('/reader/mark_story_hashes_as_read'):
            seen=(e.get('post_hashes') or [])+(e.get('response_hashes') or [])
            require(not any(h in seen for h in unread), 'explicit open unread mark event')
    feed_events=[e for e in events if is_feed_event(e, feed_id)]
    p1=[e for e in feed_events if e['kind']=='response' and e['status']==200 and event_page_number(e)==1]
    p2=[e for e in feed_events if e['kind']=='response' and e['status']==200 and event_page_number(e)==2]
    mreq=[e for e in events if e['kind']=='request' and
          (e['url'] or '').startswith('/reader/mark_story_hashes_as_read') and target in (e.get('post_hashes') or [])]
    mres=[e for e in events if e['kind']=='response' and e['status']==200 and
          (e['url'] or '').startswith('/reader/mark_story_hashes_as_read') and target in (e.get('response_hashes') or [])]
    require(p1 and p2 and mreq and mres and p1[0]['seq']<p2[0]['seq']<mreq[0]['seq']<mres[0]['seq'],
            'explicit open order')
    require(mres[0].get('code')==1, 'explicit open mark response')
    receipt=detail['receipt']
    require(receipt and receipt['label']=='list' and receipt['status']==200 and receipt['response_code']==1 and
            target in receipt['request_hashes'] and target in receipt['response_hashes'], 'explicit open receipt')
    start=detail['mark_start']
    require(type(start) is int and 0<=start<len(result['mark_read_responses']) and
            any(r==receipt for r in result['mark_read_responses'][start:]), 'explicit open fresh receipt')
    server=detail['server']
    require(len(server)==2 and server[0]['status']==server[1]['status']==200 and
            server[0]['rows']==[[h,1] for h in hashes[:6]] and
            server[1]['rows']==[[hashes[6],1],[hashes[7],1]]+[[h,0] for h in hashes[8:12]],
            'explicit open server')


def verify_hidden_guard_natural(natural_start, natural_end, detail):
    """Hidden selected-row title animation must be a zero-displacement guarded no-op."""
    def guard_num(value):
        return type(value) in (int,float)
    hidden_row=natural_start.get('selected_row'); hidden_range=natural_start.get('scroll_range')
    require(isinstance(hidden_row,dict) and hidden_row.get('display')=='none' and
            hidden_row.get('rects')==0 and guard_num(hidden_row.get('position_top')) and
            guard_num(hidden_row.get('outer_height')) and hidden_row['outer_height']>=0 and
            isinstance(hidden_range,dict) and hidden_range.get('min')==0 and
            guard_num(hidden_range.get('max')) and hidden_range['max']>=0 and
            guard_num(hidden_range.get('client_height')) and
            guard_num(hidden_range.get('scroll_height')) and
            abs((hidden_range['scroll_height']-hidden_range['client_height'])-hidden_range['max'])<=0.01,
            'guard hidden selected row geometry')
    require(guard_num(natural_start.get('scrollTop_before')) and
            0<=natural_start['scrollTop_before']<=hidden_range['max'],
            'guard hidden selected row start range')
    recomputed_hidden=hidden_row['position_top']+natural_start['scrollTop_before']
    require(guard_num(natural_start.get('product_target')) and
            abs(natural_start['product_target']-recomputed_hidden)<=0.01 and
            abs(natural_start['product_target']-natural_start['scrollTop_before'])<=0.01 and
            natural_start.get('target_scroll_top')==natural_start['product_target'] and
            natural_start.get('observed_scrollTop')==natural_start['scrollTop_before'] and
            natural_start.get('fixture_scroll_top_before')==natural_start['scrollTop_before'] and
            guard_num(natural_start.get('fixture_anchor_scroll_top')),
            'guard hidden selected row zero product target')
    require(natural_start['guard_before_offset'] is False and
            natural_start['guard'] is True and natural_start['guard_owned'] is True and
            natural_start['guard_flags_same'] is True and natural_start['animated'] is True and
            natural_start['guard_is_object'] is True and
            natural_start['animated_duration_ms']==260 and
            natural_start['natural_deadline_at']==natural_start['at']+260,
            'guard natural start')
    require(detail['natural_completed'] is True and detail['natural_completion'] is None and
            natural_end['guard'] is False and natural_end['guard_owned'] is False and
            natural_end['old_guard_same'] is False and natural_end['animated'] is False and
            200<=natural_end['elapsed_ms']<2500 and
            natural_end.get('external_calls')==[] and
            abs(natural_end['scrollTop']-natural_start['scrollTop_before'])<=0.01 and
            abs(natural_end['scrollTop']-natural_start['product_target'])<=0.01,
            'guard natural zero-displacement completion')


def verify_guard_detail(detail, case, result):
    hashes=case['hashes']; target=hashes[4]; first=hashes[0]
    require(detail['target']==target and detail['first']==first, 'guard fixture')
    setup=detail['setup']; install=detail['install']; cancel=detail['cancel']
    natural_start=detail['natural_start']; natural_end=detail['natural_end']; final=detail['final']
    require(setup['before']['guard'] is False and setup['before']['guard_owned'] is False and
            setup['a']['guard'] is True and setup['a']['guard_owned'] is True and setup['a']['animated'] is True and
            setup['b']['guard'] is True and setup['b']['guard_owned'] is True and setup['b']['animated'] is True and
            all(v is True for v in setup['identity'].values()) and
            setup['after_old_release']['guard'] is True and
            setup['after_old_release']['guard_owned'] is True and
            setup['after_old_release']['animated'] is True and
            setup['after_stop']['guard'] is False and setup['after_stop']['guard_owned'] is False,
            'guard supersede/ownership')
    require(install['before']['guard'] is False and install['before']['guard_owned'] is False, 'guard cancel fixture')
    cap=cancel['capture']; started=cancel['started']; after=cancel['after_keydown']; settled=cancel['settled']
    require(cap and cap['trusted'] is True and cap['body'] is True and cap['key']=='ArrowDown' and
            cap['defaultPrevented'] is False and cap['guard_before'] is False and
            cap['guard_owned_before'] is False, 'guard cancel capture')
    require(started['guard'] is True and started['guard_owned'] is True and started['animated'] is True and
            started['guard_is_object'] is True and started['animated_duration_ms']==260 and
            started['natural_deadline_at']==started['at']+260, 'guard cancel start')
    deadline=started['natural_deadline_at']
    require(after and after['handled'] is True and after['trusted'] is True and after['body'] is True and
            after['key']=='ArrowDown' and 0<=after['elapsed_ms']<260 and
            after['old_natural_deadline_hit'] is False and
            after['guard'] is False and after['guard_owned'] is False and
            after['old_guard_same'] is False and after['animated'] is True, 'guard cancelled early')
    scroll_call=cancel.get('scroll_in_story')
    require(scroll_call and after.get('scroll_in_story')==scroll_call and
            type(scroll_call.get('amount')) in (int,float) and scroll_call['amount']>0 and
            scroll_call.get('direction')==1 and scroll_call.get('key_scroll') is True and
            scroll_call.get('guard_before_same') is True and scroll_call.get('animated_before') is True and
            scroll_call.get('guard_after') is False and scroll_call.get('guard_owned_after') is False and
            scroll_call.get('old_guard_same_after') is False and scroll_call.get('animated_after') is True and
            started['at']<=scroll_call.get('at',-1)<deadline and
            scroll_call.get('after_at',-1)<=after['at'], 'guard reader entry ownership')
    def release_ok(calls):
        return any(started['at']<=c.get('at',-1)<deadline and
                   c.get('old_guard_before') is True and c.get('flags_same_before') is True and
                   c.get('animated_before') is True and c.get('after_guard_owned') is False and
                   c.get('after_flags_same') is False for c in calls)
    def stop_ok(calls):
        return any(c.get('kind')=='jquery_stop' and started['at']<=c.get('at',-1)<deadline and
                   c.get('animated_before') is True and c.get('guard_owned_before') is False for c in calls)
    require(release_ok(cancel['release_calls']) and release_ok(after.get('release_calls') or []) and
            stop_ok(cancel['stop_calls']) and stop_ok(after.get('stop_calls') or []),
            'guard old animation stopped before natural deadline')
    require(settled['guard'] is False and settled['guard_owned'] is False and
            settled['animated'] is False and settled['opening_feed'] is False and
            settled['release_body_reveal'] is False and settled['active']==target and
            settled['selected'] is True and settled['selected_count']==1 and
            settled['scrollTop']>cap['scrollTop'] and cancel.get('idle_frames',0)>=2,
            'guard cancellation settled')
    frames=cancel.get('frames') or []
    require(len(frames)>=2 and
            any(f.get('animated') is True and f.get('guard_present') is False and
                f.get('scrollTop',-1)>cap['scrollTop'] for f in frames) and
            any(f.get('at',-1)>after['at'] and f.get('animated') is False and
                f.get('guard_present') is False for f in frames), 'guard new operation frame evidence')
    verify_hidden_guard_natural(natural_start, natural_end, detail)
    try:
        verify_displacement_regression(detail.get('visible_displacement'), target)
    except (AssertionError,KeyError,TypeError,ValueError):
        raise AssertionError('guard visible displacement regression') from None
    require(final['guard'] is False and final['guard_owned'] is False and
            final['release_body_reveal'] is False and final['opening_feed'] is False and
            final['active']==target and final['selected'] is True and final['selected_count']==1 and
            final['first']=={'read':0,'dom':False} and detail['first_receipts']==[], 'guard final state')
    require(detail['server']==dict(url=f"/reader/feed/{case['feed_id']}?page=1&order=newest&read_filter=all",
            status=200,rows=[[h,v] for h,v in zip(hashes[:6],[0,1,1,1,1,0])]), 'guard readback')
    require(not any(first in r['request_hashes']+r['response_hashes'] for r in result['mark_read_responses']),
            'guard marked first')


def verify_selected_unread_detail(detail, case, result):
    feed_id=case['feed_id']; hashes=case['hashes']; target=hashes[7]
    require(detail['feedId']==feed_id and detail['target']==target, 'unread selection fixture')
    def snapshot_ok(snap, server):
        require(snap['feed']==feed_id and snap['active']==target and snap['active_selected'] is True and
                snap['selected_count']==1 and snap['model_read']==0 and snap['row_dom_read'] is False and
                snap['row_dom_selected'] is True and snap['detail_count']>=1 and
                snap['detail_html_present'] is True and snap['detail_text_ok'] is True and
                all(v is False for v in snap['detail_read']) and
                'NB-layout-split' in snap['layout'].split() and snap['view']=='text' and
                snap['opening_feed'] is False and snap['opening_story'] is False and
                snap['opening_story_guard'] is False and snap['inline_pending'] is False and
                snap['page']>=2 and snap['story_count']>=12 and snap['dom_rows']>=12,
                'unread snapshot state')
        row=snap['rows'][target]
        require(row['in_collection'] is True and row['in_dom'] is True and row['model_read']==0 and
                row['dom_read'] is False and row['dom_selected'] is True, 'unread target row')
        for h in hashes[:7]:
            r=snap['rows'][h]
            require(r['model_read']==1 and r['dom_read'] is True, 'unread snapshot read rows')
        for h in hashes[8:12]:
            r=snap['rows'][h]
            require(r['model_read']==0 and r['dom_read'] is False, 'unread snapshot unread rows')
        require(len(server)==2 and server[0]['status']==server[1]['status']==200 and
                server[0]['rows']==[[h,1] for h in hashes[:6]] and
                server[1]['rows']==[[hashes[6],1]]+[[h,0] for h in hashes[7:12]],
                'unread snapshot server')
    def no_mark_events(events):
        for e in events:
            if e['kind'] in ('request','response') and (e['url'] or '').startswith('/reader/mark_story_hashes_as_read'):
                seen=(e.get('post_hashes') or [])+(e.get('response_hashes') or [])
                require(target not in seen, 'unread target mark event')
    def no_receipts(receipts):
        require(not any(target in r['request_hashes']+r['response_hashes'] for r in receipts),
                'unread target receipt')
    snapshot_ok(detail['selected'], detail['select_server'])
    no_mark_events(detail['select_events']); no_receipts(detail['select_receipts'])
    require(detail['select_ok'] is True, 'unread selection check')
    for key in ('refresh','reopen'):
        phase=detail[key]
        snapshot_ok(phase['state'], phase['server'])
        no_mark_events(phase['events']); no_receipts(phase['receipts'])
        conv=phase['converged']
        require(conv.get('timeout') is not True and conv['opening_feed'] is False and
                conv['opening_story'] is False and conv['inline_pending'] is False and
                type(phase['mark_start']) is int and phase['mark_start']>=0,
                'unread phase convergence')
    require(detail['refresh_ok'] is True and detail['reopen_ok'] is True, 'unread phase checks')


def synthetic_feed_like(url, feed_id):
    if not isinstance(url,str):
        return False
    try:
        u=urlsplit(url)
    except ValueError:
        return False
    prefix=f'/reader/feed/{feed_id}'
    return u.path==prefix or u.path.startswith(prefix+'/')


def synthetic_feed_page(url, feed_id):
    if not isinstance(url,str):
        return None
    try:
        u=urlsplit(url)
    except ValueError:
        return None
    feed_path=f'/reader/feed/{feed_id}'
    if u.scheme or u.netloc or u.path not in (feed_path, feed_path+'/'):
        return None
    pages=parse_qs(u.query,keep_blank_values=True).get('page',[])
    if len(pages)!=1 or not pages[0].isdigit() or pages[0].startswith('0'):
        return None
    page=int(pages[0])
    return page if page>0 else None


def synthetic_recovery_pairs_ok(events, feed_id, stage, pages):
    if (not isinstance(events,list) or not events or
            not isinstance(stage,str) or not stage or
            not isinstance(pages,list) or not pages):
        return None
    seen_seq=set(); last_seq=0
    for e in events:
        if (not isinstance(e,dict) or type(e.get('seq')) is not int or e['seq']<=0 or
                e['seq']<=last_seq or e['seq'] in seen_seq or
                e.get('kind') not in ('request','response') or e.get('stage')!=stage):
            return None
        last_seq=e['seq']
        seen_seq.add(e['seq'])
    feed_req=[]; feed_res=[]
    for e in events:
        if not synthetic_feed_like(e.get('url'),feed_id):
            continue
        info=synthetic_feed_page(e.get('url'),feed_id)
        if info is None or e.get('method')!='GET':
            return None
        (feed_req if e.get('kind')=='request' else feed_res).append((e,info))
    if len(feed_req)!=len(pages) or len(feed_res)!=len(pages):
        return None
    pairs=[]; prev_seq=-1
    for i,expected in enumerate(pages):
        if (not isinstance(expected,dict) or type(expected.get('page')) is not int or
                expected['page']<=0 or type(expected.get('stories')) is not int or
                expected['stories']<0):
            return None
        req,req_page=feed_req[i]; res,res_page=feed_res[i]
        if req_page!=expected['page'] or res_page!=expected['page']:
            return None
        if not (prev_seq<req['seq']<res['seq']):
            return None
        prev_seq=res['seq']
        if (res.get('request_seq')!=req['seq'] or res.get('url')!=req.get('url') or
                res.get('status')!=200 or not isinstance(res.get('stories'),list) or
                len(res['stories'])!=expected['stories']):
            return None
        pairs.append({'stage':stage,'page':expected['page'],'stories':expected['stories'],
                      'req':req,'res':res})
    return pairs


def synthetic_recovery_stage_ok(events, feed_id, stage, pages, previous_events=None):
    pairs=synthetic_recovery_pairs_ok(events,feed_id,stage,pages)
    if pairs is None:
        return False
    if previous_events is None:
        return True
    if not isinstance(previous_events,list) or not previous_events:
        return False
    prev_seq=set()
    for e in previous_events:
        if (not isinstance(e,dict) or type(e.get('seq')) is not int or e['seq']<=0 or
                e['seq'] in prev_seq):
            return False
        prev_seq.add(e['seq'])
    return min(e['seq'] for e in events)>max(prev_seq)


def synthetic_trace_ok(snapshot, events, feed_id, page, failure_stage,
                       recovery_stage=None, recovery_events=None, recovery_pages=None):
    if (not isinstance(snapshot,dict) or not isinstance(events,list) or not events or
            not isinstance(failure_stage,str) or not failure_stage):
        return False
    recovery_pages=[] if recovery_pages is None else recovery_pages
    if not isinstance(recovery_pages,list):
        return False
    recovery_pairs=[]
    if recovery_pages:
        if not isinstance(recovery_stage,str) or not recovery_stage:
            return False
        recovery_pairs=synthetic_recovery_pairs_ok(
            recovery_events,feed_id,recovery_stage,recovery_pages)
        if recovery_pairs is None:
            return False
    else:
        if recovery_stage is not None:
            return False
        if recovery_events not in (None,[]):
            return False
    reqs=snapshot.get('requests'); mats=snapshot.get('matched')
    if (not isinstance(reqs,list) or not isinstance(mats,list) or
            len(reqs)!=snapshot.get('expected_count') or len(mats)!=snapshot.get('expected_count')):
        return False
    expected_status=snapshot.get('expected_status')
    if any(not isinstance(e,dict) for e in events):
        return False
    seq_seen=set(); last_event_seq=0
    for e in events:
        seq=e.get('seq')
        if type(seq) is not int or seq<=0 or seq<=last_event_seq or seq in seq_seen:
            return False
        last_event_seq=seq
        seq_seen.add(seq)
    req_by_seq={e.get('seq'):e for e in events if e.get('kind')=='request'}
    res_by_seq={e.get('seq'):e for e in events if e.get('kind')=='response'}
    seen_req=set(); seen_res=set()
    for i,(q,m) in enumerate(zip(reqs,mats)):
        if not isinstance(q,dict) or not isinstance(m,dict):
            return False
        if q.get('request_index')!=i+1 or m.get('request_index')!=i+1:
            return False
        if q.get('stage')!=failure_stage or m.get('stage')!=failure_stage:
            return False
        trs=q.get('trace_request_seq'); trr=m.get('trace_response_seq')
        if type(trs) is not int or trs<=0 or trs in seen_req:
            return False
        seen_req.add(trs)
        if (synthetic_feed_page(q.get('url'),feed_id)!=page or q.get('method')!='GET'):
            return False
        if (m.get('trace_request_seq')!=trs or type(trr) is not int or trr<=0 or
                trr in seen_res or m.get('status')!=expected_status or
                m.get('method')!='GET' or m.get('url')!=q.get('url')):
            return False
        seen_res.add(trr)
        re=req_by_seq.get(trs); res=res_by_seq.get(trr)
        if (not re or re.get('method')!='GET' or re.get('url')!=q.get('url') or
                re.get('stage')!=failure_stage or
                synthetic_feed_page(re.get('url'),feed_id)!=page):
            return False
        if (not res or res.get('status')!=expected_status or res.get('method')!='GET' or
                res.get('url')!=q.get('url') or res.get('request_seq')!=trs or
                res.get('stage')!=failure_stage or
                synthetic_feed_page(res.get('url'),feed_id)!=page or not (trs<trr)):
            return False
        if i>0:
            prev_req=reqs[i-1]; prev_mat=mats[i-1]
            if not (prev_req.get('trace_request_seq')<trs):
                return False
            if not (prev_mat.get('trace_response_seq')<trr):
                return False
            if not (prev_mat.get('trace_response_seq')<trs):
                return False
    matched_req_seqs={q['trace_request_seq'] for q in reqs}
    matched_res_seqs={m['trace_response_seq'] for m in mats}
    last_matched_res_seq=mats[-1]['trace_response_seq'] if mats else 0
    allowed_req={q['trace_request_seq']:failure_stage for q in reqs}
    allowed_res={m['trace_response_seq']:failure_stage for m in mats}
    prev_seq=last_matched_res_seq
    for pair in recovery_pairs:
        req=pair['req']; res=pair['res']
        if req['seq'] in matched_req_seqs or res['seq'] in matched_res_seqs:
            return False
        mr=req_by_seq.get(req['seq']); ms=res_by_seq.get(res['seq'])
        if (not mr or mr.get('kind')!='request' or mr.get('method')!='GET' or
                mr.get('url')!=req.get('url') or mr.get('stage')!=recovery_stage or
                synthetic_feed_page(mr.get('url'),feed_id)!=pair['page']):
            return False
        if (not ms or ms.get('kind')!='response' or ms.get('method')!='GET' or
                ms.get('url')!=req.get('url') or ms.get('status')!=200 or
                ms.get('stage')!=recovery_stage or ms.get('request_seq')!=mr.get('seq') or
                synthetic_feed_page(ms.get('url'),feed_id)!=pair['page']):
            return False
        if (not isinstance(ms.get('stories'),list) or
                len(ms['stories'])!=pair['stories'] or ms.get('stories')!=res.get('stories')):
            return False
        if not (prev_seq<mr['seq']<ms['seq']):
            return False
        prev_seq=ms['seq']
        allowed_req[mr['seq']]=recovery_stage
        allowed_res[ms['seq']]=recovery_stage
    relevant_pages={page}|{p['page'] for p in recovery_pages}
    for e in events:
        if e.get('kind') not in ('request','response'):
            return False
        if not synthetic_feed_like(e.get('url'),feed_id):
            continue
        info=synthetic_feed_page(e.get('url'),feed_id)
        if info is None:
            return False
        if not recovery_pages and info!=page:
            return False
        if info not in relevant_pages:
            continue
        if e.get('method')!='GET':
            return False
        if e.get('kind')=='request':
            if allowed_req.get(e['seq'])!=e.get('stage'):
                return False
        elif allowed_res.get(e['seq'])!=e.get('stage'):
            return False
    return bool(reqs) and all(
        any(e.get('kind')=='request' and e.get('seq')==q.get('trace_request_seq')
            for e in events) for q in reqs)


def synthetic_http_ok(snapshot, result, ident, purpose, feed_id, page, scenario='list', events=None,
                      failure_stage=None, recovery_stage=None, recovery_events=None,
                      recovery_pages=None):
    keys={'id','scenario','purpose','method','path','page','expected_status','expected_count',
          'expected_statuses','matched_count','actual_statuses','route_fulfilled','closed',
          'closed_at','aborted_extra','expected_exhausted','matched','requests'}
    require(isinstance(failure_stage,str) and bool(failure_stage),'synthetic HTTP failure stage')
    require(isinstance(snapshot,dict) and set(snapshot)==keys,'synthetic HTTP keys')
    require(snapshot['id']==ident and snapshot['scenario']==scenario and
            snapshot['purpose']==purpose and snapshot['method']=='GET' and
            snapshot['path']==f'/reader/feed/{feed_id}' and snapshot['page']==page and
            snapshot['expected_status']==500 and snapshot['expected_count']==2 and
            snapshot['expected_statuses']==[500,500] and snapshot['matched_count']==2 and
            snapshot['actual_statuses']==[500,500] and snapshot['route_fulfilled']==2 and
            snapshot['closed'] is True and type(snapshot['closed_at']) is int and
            snapshot['closed_at']>0 and snapshot['aborted_extra']==0 and
            snapshot['expected_exhausted']==0 and
            isinstance(snapshot['matched'],list) and len(snapshot['matched'])==2 and
            isinstance(snapshot['requests'],list) and len(snapshot['requests'])==2,
            'synthetic HTTP expected/actual summary')
    failed_open=ident=='list:failed_feed_open_page1'
    expected_guard=False if failed_open else True
    actions=['fulfilled_500','fulfilled_500'] if failed_open else ['held','fulfilled_500']
    request_keys={'at','request_index','trace_request_seq','stage','method','page','url',
                  'route_action','matched','expected_exhausted','group_active','opening_feed',
                  'page_load_guard','counts_page','scrollTop'}
    for i,entry in enumerate(snapshot['requests']):
        require(isinstance(entry,dict) and set(entry)==request_keys,
                'synthetic HTTP request keys')
        page_no=synthetic_feed_page(entry.get('url'),feed_id)
        require(type(entry['at']) is int and entry['request_index']==i+1 and
                type(entry['trace_request_seq']) is int and entry['trace_request_seq']>0 and
                entry['stage']==failure_stage and entry['method']=='GET' and
                entry['page']==page and page_no==page and entry['route_action']==actions[i] and
                entry['matched'] is True and entry['expected_exhausted'] is False and
                entry['group_active'] is True and entry['opening_feed'] is True and
                entry['page_load_guard'] is expected_guard and
                entry['counts_page']==page and
                type(entry['scrollTop']) in (int,float) and entry['scrollTop']>=0,
                'synthetic HTTP request attribution')
    matched_keys={'at','scenario','purpose','status','method','url','page','request_index',
                  'trace_request_seq','trace_response_seq','stage','route_action','matched',
                  'expected_exhausted','group_active','opening_feed','page_load_guard',
                  'counts_page','scrollTop'}
    for i,entry in enumerate(snapshot['matched']):
        require(isinstance(entry,dict) and set(entry)==matched_keys,
                'synthetic HTTP matched entry keys')
        page_no=synthetic_feed_page(entry.get('url'),feed_id)
        require(type(entry['at']) is int and entry['scenario']==scenario and
                entry['purpose']==purpose and entry['status']==500 and
                entry['method']=='GET' and entry['page']==page and page_no==page and
                entry['request_index']==i+1 and
                entry['trace_request_seq']==snapshot['requests'][i]['trace_request_seq'] and
                type(entry['trace_response_seq']) is int and entry['trace_response_seq']>0 and
                entry['url']==snapshot['requests'][i]['url'] and
                entry['stage']==failure_stage and
                entry['route_action']==actions[i] and entry['matched'] is True and
                entry['expected_exhausted'] is False and entry['group_active'] is True and
                entry['opening_feed'] is True and
                entry['page_load_guard'] is expected_guard and
                entry['counts_page']==page and
                type(entry['scrollTop']) in (int,float) and entry['scrollTop']>=0,
                'synthetic HTTP matched response attribution')
    require(isinstance(events,list) and events and synthetic_trace_ok(
            snapshot,events,feed_id,page,failure_stage,recovery_stage,
            recovery_events,recovery_pages),
            'synthetic HTTP real trace cross-binding')
    group=next((g for g in result['synthetic_http'] if g.get('id')==ident),None)
    require(group==snapshot,'synthetic HTTP top-level evidence mismatch')
    return True


def verify_failure_recovery_detail(detail, case, result):
    feed_id=case['feed_id']; hashes=case['hashes']; unread=hashes[7:12]; read_story=hashes[2]
    require(detail['feedId']==feed_id and detail['failed']==2 and
            detail.get('expected_http_ok') is True, 'failure fixture')
    synthetic=synthetic_http_ok(detail['failure'].get('expected_http'),result,
        'list:failed_feed_open_page1','failed_feed_open_recovery',feed_id,1,
        events=detail['failure'].get('events'),failure_stage='failed_open_failure')
    require(synthetic is True,'failure synthetic HTTP attribution')
    before=detail['before']; conv=detail['failure']['converged']; state=detail['failure']['state']
    require(conv.get('timeout') is not True and conv['opening_feed'] is False and
            conv['opening_story'] is False and conv['inline_pending'] is False and
            conv['feed_open_state'] is None and conv['token']!=before['token'] and
            conv['generation']>before['generation'] and conv['failed']==2, 'failure convergence')
    require(state['opening_feed'] is False and state['opening_story'] is False and
            state['opening_story_guard'] is False and state['inline_pending'] is False and
            state['feed_open_state'] is None and state['token']==conv['token'] and
            state['generation']==conv['generation'] and state['token']!=before['token'],
            'failure cleanup state')
    events=detail['failure']['events']
    failure_reqs=[e for e in events if e['kind']=='request' and is_feed_event(e,feed_id)]
    failure_res=[e for e in events if e['kind']=='response' and is_feed_event(e,feed_id)]
    require(len(failure_reqs)==2 and len(failure_res)==2 and
            all(e.get('method')=='GET' and event_page_number(e)==1 for e in failure_reqs) and
            all(e.get('method')=='GET' and event_page_number(e)==1 and e['status']==500 for e in failure_res) and
            all(any(e.get('request_seq')==r['seq'] for e in failure_res) for r in failure_reqs),
            'failure actual request/response completion')
    for e in events:
        if e['kind'] in ('request','response') and (e['url'] or '').startswith('/reader/mark_story_hashes_as_read'):
            seen=(e.get('post_hashes') or [])+(e.get('response_hashes') or [])
            require(not any(h in seen for h in unread), 'failure unread mark event')
    require(not any(any(h in r['request_hashes']+r['response_hashes'] for h in unread)
                    for r in detail['failure']['receipts']), 'failure unread receipt')
    rconv=detail['recovery']['converged']; rstate=detail['recovery']['state']
    require(rconv.get('timeout') is not True and rconv['opening_feed'] is False and
            rconv['opening_story'] is False and rconv['inline_pending'] is False and
            rconv['stories']>=6, 'recovery convergence')
    require(rstate['active_feed']==feed_id and 'NB-layout-split' in rstate['layout'].split() and
            rstate['view']=='text' and rstate['opening_feed'] is False and
            rstate['opening_story'] is False and rstate['opening_story_guard'] is False and
            rstate['inline_pending'] is False and rstate['active']==read_story and
            rstate['active_selected'] is True and rstate['selected_count']==1 and
            rstate['model_read']==1 and rstate['row_dom_read'] is True and
            rstate['row_dom_selected'] is True and rstate['detail_present'] is True and
            rstate['detail_read'] is True and rstate['story_count']>=6 and
            rstate['dom_rows']>=6 and rstate['feed_open_state'] and
            type(rstate['feed_open_state'].get('token')) is int, 'recovery state')
    recovery_res=[e for e in detail['recovery']['events'] if e['kind']=='response' and e['status']!=200]
    require(not recovery_res,'recovery unexpected HTTP error')
    require(synthetic_recovery_stage_ok(detail['recovery'].get('events'),feed_id,
            'failed_open_recovery',[{'page':1,'stories':6}],
            previous_events=detail['failure'].get('events')),
            'recovery stage trace binding')
    for e in detail['recovery']['events']:
        if e['kind'] in ('request','response') and (e['url'] or '').startswith('/reader/mark_story_hashes_as_read'):
            seen=(e.get('post_hashes') or [])+(e.get('response_hashes') or [])
            require(not any(h in seen for h in unread), 'recovery unread mark event')
    require(not any(any(h in r['request_hashes']+r['response_hashes'] for h in unread)
                    for r in detail['recovery']['receipts']), 'recovery unread receipt')
    server=detail['recovery']['server']
    require(len(server)==2 and server[0]['status']==server[1]['status']==200 and
            server[0]['rows']==[[h,1] for h in hashes[:6]] and
            server[1]['rows']==[[hashes[6],1],[hashes[7],1]]+[[h,0] for h in hashes[8:12]],
            'recovery server')


def verify_displacement_regression(reg, selected=None):
    """Validate the independent visible-row title scroll displacement regression."""
    def num(value):
        return type(value) in (int, float)

    require(isinstance(reg, dict), 'pagination displacement regression record')
    require(reg.get('ok') is True, 'pagination displacement regression ok')
    require(reg.get('target_visible') is True and reg.get('fallback_used') is False,
            'pagination displacement visible/fallback flags')
    require(isinstance(reg.get('target_hash'), str) and reg['target_hash'] and
            (selected is None or reg['target_hash'] != selected),
            'pagination displacement target identity')

    row = reg.get('row_before')
    require(isinstance(row, dict) and row.get('display') not in (None, 'none') and
            type(row.get('rects')) is int and row['rects'] > 0 and
            row.get('visible') is True and num(row.get('position_top')) and
            num(row.get('outer_height')) and row['outer_height'] >= 0,
            'pagination displacement row geometry fields')
    rect = row.get('rect')
    require(isinstance(rect, dict) and
            all(num(rect.get(k)) for k in ('top', 'bottom', 'left', 'right', 'width', 'height')) and
            rect['width'] > 0 and rect['height'] > 0 and
            abs((rect['right'] - rect['left']) - rect['width']) <= 0.2 and
            abs((rect['bottom'] - rect['top']) - rect['height']) <= 0.2,
            'pagination displacement row rect')
    viewport = reg.get('available_viewport')
    require(isinstance(viewport, dict) and num(viewport.get('width')) and
            num(viewport.get('height')) and viewport['width'] > 0 and viewport['height'] > 0,
            'pagination displacement available viewport')
    bounds = reg.get('visibility_bounds')
    require(isinstance(bounds, dict) and
            all(num(bounds.get(k)) for k in ('top', 'bottom', 'left', 'right')) and
            0 <= bounds['left'] < bounds['right'] <= viewport['width'] + 0.2 and
            0 <= bounds['top'] < bounds['bottom'] <= viewport['height'] + 0.2 and
            rect['right'] > bounds['left'] and rect['left'] < bounds['right'] and
            rect['bottom'] > bounds['top'] and rect['top'] < bounds['bottom'],
            'pagination displacement visible geometry')
    scroller = reg.get('scroller_rect')
    require(isinstance(scroller, dict) and
            all(num(scroller.get(k)) for k in ('top', 'bottom', 'left', 'right', 'width', 'height')) and
            scroller['width'] > 0 and scroller['height'] > 0 and
            abs((scroller['right'] - scroller['left']) - scroller['width']) <= 0.2 and
            abs((scroller['bottom'] - scroller['top']) - scroller['height']) <= 0.2 and
            bounds['left'] >= scroller['left'] - 0.3 and bounds['right'] <= scroller['right'] + 0.3 and
            bounds['top'] >= scroller['top'] - 0.3 and bounds['bottom'] <= scroller['bottom'] + 0.3,
            'pagination displacement scroller geometry')

    scroll_range = reg.get('scroll_range')
    require(isinstance(scroll_range, dict) and scroll_range.get('min') == 0 and
            num(scroll_range.get('max')) and num(scroll_range.get('client_height')) and
            num(scroll_range.get('scroll_height')) and num(scroll_range.get('viewport_height')) and
            scroll_range['viewport_height'] > 0 and
            scroll_range['scroll_height'] >= scroll_range['client_height'] and
            abs((scroll_range['scroll_height'] - scroll_range['client_height']) - scroll_range['max']) <= 0.01 and
            scroll_range['max'] >= 0 and num(reg.get('max_scroll_top')) and
            abs(reg['max_scroll_top'] - scroll_range['max']) <= 0.01 and
            num(reg.get('scroll_height')) and num(reg.get('client_height')) and
            abs(reg['scroll_height'] - scroll_range['scroll_height']) <= 0.01 and
            abs(reg['client_height'] - scroll_range['client_height']) <= 0.01,
            'pagination displacement scroll range')

    for key in ('start_scroll_top', 'end_scroll_top', 'base_scroll_top', 'restored_scroll_top',
                'target_computed', 'expected_delta', 'actual_delta'):
        require(num(reg.get(key)), 'pagination displacement numeric field ' + key)
    start = reg['start_scroll_top']; end = reg['end_scroll_top']; base = reg['base_scroll_top']
    target = reg['target_computed']
    require(start == base and 0 <= start <= scroll_range['max'] and
            reg['restored_scroll_top'] == base,
            'pagination displacement base and restored scroll positions')
    recomputed = row['position_top'] + start
    require(abs(target - recomputed) <= 0.01 and 0 <= target <= scroll_range['max'],
            'pagination displacement independently recomputed product target')
    require(reg.get('target_matches_row') is True and reg.get('target_in_scroll_range') is True,
            'pagination displacement target flags')
    expected = target - start
    require(abs(reg['expected_delta'] - expected) <= 0.01 and
            abs(reg['expected_delta']) >= 40,
            'pagination displacement expected delta')
    actual = end - start
    require(abs(reg['actual_delta'] - actual) <= 0.01 and
            abs(reg['actual_delta']) >= 40 and
            (reg['actual_delta'] > 0) == (reg['expected_delta'] > 0) and
            abs(reg['actual_delta'] - reg['expected_delta']) <= 1,
            'pagination displacement actual movement matches product target')

    require(reg.get('animated_started') is True and reg.get('animated_finished') is True and
            reg.get('guard_started') is True and reg.get('guard_released') is True,
            'pagination displacement animation and guard flags')
    require(num(reg.get('duration_ms')) and 200 <= reg['duration_ms'] < 1500,
            'pagination displacement animation duration')
    samples = reg.get('samples')
    require(isinstance(samples, list) and len(samples) >= 2 and
            all(isinstance(x, dict) and num(x.get('at')) and num(x.get('scrollTop')) and
                isinstance(x.get('animated'), bool) and isinstance(x.get('guard_same'), bool)
                for x in samples),
            'pagination displacement sample shape')
    require(all(samples[i]['at'] <= samples[i + 1]['at'] for i in range(len(samples) - 1)) and
            all(-0.01 <= x['scrollTop'] <= scroll_range['max'] + 0.01 for x in samples) and
            reg.get('sample_count') == len(samples) and
            reg.get('animated_sample_count') == sum(1 for x in samples if x['animated']) and
            reg.get('moving_sample_count') == sum(1 for x in samples if x['scrollTop'] != start) and
            reg['animated_sample_count'] >= 1 and reg['moving_sample_count'] >= 1,
            'pagination displacement sample counts')
    require(samples[-1]['animated'] is False and samples[-1]['guard_same'] is False and
            abs(samples[-1]['scrollTop'] - end) <= 0.01 and
            any(x['animated'] is True and x['guard_same'] is True for x in samples) and
            all(x['guard_same'] is True for x in samples if x['animated'] is True) and
            any(x['animated'] is True and x['scrollTop'] != start for x in samples),
            'pagination displacement animation ownership and movement frames')


def pagination_error_ok(detail):
    return isinstance(detail,dict) and 'pagination_error' in detail and detail['pagination_error'] is None


def verify_pagination_failure_detail(detail, case, result):
    feed_id=case['feed_id']; hashes=case['hashes']; selected=hashes[2]; unread=hashes[8:12]
    require(detail['feedId']==feed_id and detail['selected_hash']==selected, 'pagination failure fixture')
    require(pagination_error_ok(detail),
            'pagination failure diagnostic must be absent on success')
    def read_ok(s):
        require(isinstance(s,dict) and s.get('active')==selected and s.get('active_selected') is True and
                s.get('selected_count')==1 and s.get('model_read')==1 and s.get('row_dom_read') is True and
                s.get('row_dom_selected') is True and s.get('detail_present') is True and
                s.get('detail_text_ok') is True and isinstance(s.get('layout'),str) and
                'NB-layout-list' in s['layout'].split() and s.get('view')=='text' and
                type(s.get('no_more_stories')) is bool and type(s.get('end_line_count')) is int and
                type(s.get('stories_error_present')) is bool and
                isinstance(s.get('stories_error_text'),str),
                'pagination failure reading state and snapshot fields')
    selected_before=detail['selected_before']
    pending=detail['pending']; after_error=detail['after_error']; restored=detail['restored']
    read_ok(selected_before); read_ok(pending); read_ok(after_error); read_ok(restored)
    require(selected_before['inline_pending'] is False and selected_before['page']==2 and
            selected_before['opening_feed'] is True and selected_before['page_load_guard'] is True and
            selected_before['no_more_stories'] is False and
            selected_before['view_generation']==selected_before['feed_open_token'] and
            selected_before['feed_open_state_token']==selected_before['feed_open_token'],
            'pagination failure initial selected reading state')
    require(pending['inline_pending'] is True and pending['inline_status']=='pending' and
            pending['inline_locked'] is False and pending['page']==2 and
            pending['opening_feed'] is True and pending['page_load_guard'] is True and
            pending['opening_story'] is False and pending['opening_story_guard'] is False and
            pending['no_more_stories'] is False and pending['inline_anchor']==selected and
            pending['inline_generation']>selected_before['inline_generation'] and
            type(pending['feed_open_token']) is int and pending['feed_open_token']>0 and
            pending['view_generation']==pending['feed_open_token'] and
            pending['feed_open_state_token']==pending['feed_open_token'] and
            pending['view_generation']==selected_before['view_generation'] and
            pending['feed_open_token']==selected_before['feed_open_token'] and
            pending['feed_open_state_token']==selected_before['feed_open_state_token'],
            'pagination failure inline restore pending fixture')
    require(after_error['inline_pending'] is True and after_error['inline_status']=='pending' and
            after_error['inline_generation']==pending['inline_generation'] and
            after_error['inline_anchor']==selected and after_error['page']==1 and
            after_error['opening_feed'] is False and after_error['page_load_guard'] is False and
            after_error['opening_story'] is False and after_error['opening_story_guard'] is False and
            after_error['no_more_stories'] is False and after_error['end_line_count']==0 and
            after_error['stories_error_present'] is True and
            after_error['view_generation']==pending['view_generation'] and
            after_error['feed_open_token']==pending['feed_open_token'] and
            after_error['feed_open_state_token']==pending['feed_open_state_token'],
            'pagination failure preserved inline restore ownership')
    require(restored['inline_pending'] is False and restored['inline_locked'] is True and
            restored['inline_status']=='restored' and
            restored['inline_generation']==pending['inline_generation'] and
            restored['inline_anchor']==selected and restored['page']==1 and
            restored['opening_feed'] is False and restored['page_load_guard'] is False and
            restored['opening_story'] is False and restored['opening_story_guard'] is False and
            restored['no_more_stories'] is False and restored['end_line_count']==0 and
            restored['view_generation']==pending['view_generation'] and
            restored['feed_open_token']==pending['feed_open_token'] and
            restored['feed_open_state_token']==pending['feed_open_state_token'],
            'pagination failure inline restore completed')
    synthetic_http_ok(detail['page2_failure'].get('expected_http'),result,
        'list:pagination_failure_page2','pagination_failure_page2',feed_id,2,
        events=detail.get('events'),failure_stage='failure_page2',
        recovery_stage='recovery_page2',recovery_events=detail.get('page2_success_events'),
        recovery_pages=[{'page':2,'stories':6}])
    page2=detail['page2_success']; read_ok(page2)
    require(page2['page']>=2 and page2['story_count']==12 and page2['dom_rows']==12 and
            page2['no_more_stories'] is False and
            page2['opening_story'] is False and page2['opening_story_guard'] is False and
            page2['view_generation']==pending['view_generation'] and
            page2['feed_open_token']==pending['feed_open_token'] and
            page2['feed_open_state_token']==pending['feed_open_state_token'],
            'pagination later page 2 success state')
    ev2=detail['page2_success_events']
    req2=[e for e in ev2 if e['kind']=='request' and is_feed_event(e,feed_id) and event_page_number(e)==2]
    res2=[e for e in ev2 if e['kind']=='response' and is_feed_event(e,feed_id) and event_page_number(e)==2]
    require(len(req2)==1 and len(res2)==1 and req2[0].get('method')=='GET' and
            res2[0].get('status')==200 and res2[0].get('request_seq')==req2[0]['seq'] and
            req2[0]['seq']<res2[0]['seq'] and
            isinstance(res2[0].get('stories'),list) and len(res2[0]['stories'])==6 and
            all(e.get('view_generation')==pending['view_generation'] and
                e.get('feed_open_token')==pending['feed_open_token'] and
                e.get('active_feed')==str(feed_id) for e in req2+res2),
            'pagination later page 2 request/response')
    try:
        verify_displacement_regression(detail.get('displacement_regression'), selected)
    except (AssertionError,KeyError,TypeError,ValueError):
        raise AssertionError('pagination independent displacement regression') from None
    start=detail['animation_start']; read_ok(start)
    require(start['selected_hash']==selected and start['guard_present'] is True and
            start['guard_owned'] is True and start['guard_same_flags'] is True and
            start['guard_is_object'] is True and start['animated'] is True and
            start['page']==3 and start['opening_feed'] is True and
            start['no_more_stories'] is False and
            start['view_generation']==pending['view_generation'] and
            start['feed_open_token']==pending['feed_open_token'] and
            start['feed_open_state_token']==pending['feed_open_state_token'] and
            start['fixture_anchor_scroll_top']!=start['fixture_scroll_top_before'] and
            start['scrollTop_before']==start['fixture_scroll_top_before'] and
            isinstance(start.get('selected_row'),dict) and
            start['selected_row'].get('display')=='none' and start['selected_row'].get('rects')==0 and
            start.get('product_target')==start['scrollTop_before'] and
            isinstance(start.get('scroll_range'),dict) and
            type(start['scroll_range'].get('max')) is int and
            start['scroll_range']['max']>=start['scrollTop_before'] and
            type(start['scroll_range'].get('client_height')) is int and
            type(start['scroll_range'].get('scroll_height')) is int and
            start['scroll_range']['scroll_height']-start['scroll_range']['client_height']==start['scroll_range']['max'],
            'pagination animation owned start')
    synthetic_http_ok(detail['page3_failure'].get('expected_http'),result,
        'list:pagination_failure_page3','pagination_failure_page3',feed_id,3,
        events=detail.get('events'),failure_stage='failure_page3',
        recovery_stage='recovery_page3',recovery_events=detail.get('page3_success_events'),
        recovery_pages=[{'page':3,'stories':4},{'page':4,'stories':0}])
    err=detail['error_state']; read_ok(err)
    require(err['page']==2 and err['opening_feed'] is False and err['page_load_guard'] is False and
            err['no_more_stories'] is False and err['end_line_count']==0 and
            err['stories_error_present'] is True and
            err['view_generation']==pending['view_generation'] and
            err['feed_open_token']==pending['feed_open_token'] and
            err['feed_open_state_token']==pending['feed_open_state_token'],
            'pagination animation failure cleanup state')
    end=detail['animation_end']; read_ok(end)
    require(end['guard'] is False and end['guard_owned'] is False and
            end['animated'] is False and end['page']==2 and end['opening_feed'] is False and
            end['page_load_guard'] is False and end['no_more_stories'] is False and
            end['end_line_count']==0 and end['stories_error_present'] is True and
            end['view_generation']==pending['view_generation'] and
            end['feed_open_token']==pending['feed_open_token'] and
            end['feed_open_state_token']==pending['feed_open_state_token'] and
            end['scrollTop']==start['scrollTop_before'] and
            isinstance(end.get('at'),(int,float)) and
            start['started_at']+200<=end['at']<start['started_at']+2500 and
            all(f.get('scrollTop')==start['scrollTop_before'] for f in (end.get('frames') or [])),
            'pagination animation completion state')
    spy=end['spy']
    require(spy['stops']==[] and spy['releases']==[] and len(spy['errors'])==1,
            'pagination failure did not stop independent animation')
    error_call=spy['errors'][0]
    require(error_call['guard_present'] is True and error_call['guard_owned'] is True and
            error_call['guard_same'] is True and error_call['animated'] is True and
            error_call['page']==2 and error_call['opening_feed'] is False and
            error_call['view_generation']==start['view_generation'] and
            error_call['feed_open_token']==start['feed_open_token'] and
            error_call['feed_open_state_token']==start['feed_open_state_token'] and
            type(error_call['at']) in (int,float) and
            start['started_at']<=error_call['at']<start['started_at']+260,
            'pagination failure observer ownership at error time')
    frames=end.get('frames') or []
    require(len(frames)>=2 and
            any(f.get('guard_same') is True and f.get('animated') is True for f in frames) and
            any(type(f.get('at')) in (int,float) and f['at']>=error_call['at'] and
                f.get('guard_same') is False and f.get('animated') is False for f in frames),
            'pagination animation frame evidence')
    nonempty=detail['page3_nonempty']; read_ok(nonempty)
    require(nonempty['page']==4 and nonempty['opening_feed'] is True and
            nonempty['page_load_guard'] is True and nonempty['no_more_stories'] is False and
            nonempty['end_line_count']==1 and nonempty['story_count']==16 and
            nonempty['dom_rows']==16 and
            nonempty['view_generation']==pending['view_generation'] and
            nonempty['feed_open_token']==pending['feed_open_token'] and
            nonempty['feed_open_state_token']==pending['feed_open_state_token'],
            'pagination page 3 non-empty state is not exhausted')
    page3=detail['page3_success']; read_ok(page3)
    require(page3['page']==4 and page3['no_more_stories'] is True and
            page3['story_count']==16 and page3['dom_rows']==16 and
            page3['opening_feed'] is False and page3['page_load_guard'] is False and
            page3['opening_story'] is False and page3['opening_story_guard'] is False and
            page3['view_generation']==pending['view_generation'] and
            page3['feed_open_token']==pending['feed_open_token'] and
            page3['feed_open_state_token']==pending['feed_open_state_token'],
            'pagination later page 3 and 4 success state')
    ev3=detail['page3_success_events']
    req3=[e for e in ev3 if e['kind']=='request' and is_feed_event(e,feed_id) and event_page_number(e)==3]
    res3=[e for e in ev3 if e['kind']=='response' and is_feed_event(e,feed_id) and event_page_number(e)==3]
    req4=[e for e in ev3 if e['kind']=='request' and is_feed_event(e,feed_id) and event_page_number(e)==4]
    res4=[e for e in ev3 if e['kind']=='response' and is_feed_event(e,feed_id) and event_page_number(e)==4]
    require(len(req3)==1 and len(res3)==1 and len(req4)==1 and len(res4)==1 and
            req3[0].get('method')=='GET' and res3[0].get('status')==200 and
            res3[0].get('request_seq')==req3[0]['seq'] and
            req3[0]['seq']<res3[0]['seq']<req4[0]['seq']<res4[0]['seq'] and
            req4[0].get('method')=='GET' and res4[0].get('status')==200 and
            res4[0].get('request_seq')==req4[0]['seq'] and
            isinstance(res3[0].get('stories'),list) and len(res3[0]['stories'])==4 and
            res4[0].get('stories')==[] and
            all(e.get('view_generation')==pending['view_generation'] and
                e.get('feed_open_token')==pending['feed_open_token'] and
                e.get('active_feed')==str(feed_id) for e in req3+res3+req4+res4),
            'pagination later page 3 and 4 request/response')
    events=detail['events']
    feed_res=[e for e in events if e['kind']=='response' and is_feed_event(e,feed_id)]
    feed_req=[e for e in events if e['kind']=='request' and is_feed_event(e,feed_id)]
    def page_status(page,status):
        return [e for e in feed_res if event_page_number(e)==page and e['status']==status]
    expected_stages={(1,200):'failure_page2',(2,500):'failure_page2',
                     (2,200):'recovery_page2',(3,500):'failure_page3',
                     (3,200):'recovery_page3',(4,200):'recovery_page3'}
    require(len(page_status(1,200))==1 and len(page_status(2,500))==2 and
            len(page_status(2,200))==1 and len(page_status(3,500))==2 and
            len(page_status(3,200))==1 and len(page_status(4,200))==1 and
            len(feed_req)==len(feed_res)==8 and
            all(e['status'] in (200,500) and e.get('method')=='GET' and
                e.get('stage')==expected_stages.get((event_page_number(e),e['status']))
                for e in feed_res) and
            all(e.get('method')=='GET' for e in feed_req) and
            all(any(r.get('seq')==e.get('request_seq') and r.get('stage')==e.get('stage')
                    for r in feed_req) for e in feed_res) and
            all(sum(1 for e in feed_res if e.get('request_seq')==r.get('seq'))==1
                for r in feed_req) and
            all(e.get('view_generation')==pending['view_generation'] and
                e.get('feed_open_token')==pending['feed_open_token'] and
                e.get('active_feed')==str(feed_id) for e in feed_req+feed_res),
            'pagination complete request/response evidence')
    for e in events:
        if e['kind'] in ('request','response') and (e['url'] or '').startswith('/reader/mark_story_hashes_as_read'):
            seen=(e.get('post_hashes') or [])+(e.get('response_hashes') or [])
            require(not any(h in seen for h in unread), 'pagination failure unread mark event')
    require(detail['receipts']==[], 'pagination failure receipts')
    server=detail['server']
    require(len(server)==2 and server[0]['status']==server[1]['status']==200 and
            server[0]['rows']==[[h,1] for h in hashes[:6]] and
            server[1]['rows']==[[hashes[6],1],[hashes[7],1]]+[[h,0] for h in hashes[8:12]],
            'pagination failure server readback')


def verify_missing_selected_detail(detail, case, result):
    feed_id=case['feed_id']; hashes=case['hashes']; missing=hashes[7]; selected=hashes[2]
    require(detail['feedId']==feed_id and detail['missing_hash']==missing and
            detail['selected_read_hash']==selected and detail['filtered_page2_responses']==1,
            'missing selected fixture')
    before=detail['before']; state=detail['state']; events=detail['events']
    expected_unread=hashes[8:]
    def unread_ok(snap):
        require(isinstance(snap,dict) and isinstance(snap.get('unread_hashes'),list) and
                len(snap['unread_hashes'])>0 and snap['unread_hashes']==expected_unread and
                snap.get('newest_unread_hash')==hashes[8],
                'missing selected unread candidate state')
    require(before['active_feed']==feed_id and before['page']==4 and
            before['no_more_stories'] is True and before['story_count']==16 and
            before['dom_rows']==16 and before['active']==missing and
            before['active_selected'] is True and before['selected_count']==1 and
            before['missing_read']==1 and before['preference']=='newest' and
            before['raw_preference']=='newest' and
            before['viewport']=={'w':1200,'h':844} and
            'NB-layout-split' in before['layout'].split() and before['view']=='text' and
            before['token']==before['generation'],
            'missing selected desktop newest precondition')
    require(before['selected_row_hash']==missing and
            before['text_pane_present'] is True and before['text_pane_visible'] is True and
            before['detail_present'] is True and before['detail_text_ok'] is True and
            before['detail_hash']==missing and before['target_detail_present'] is True and
            before['target_detail_visible'] is True and
            type(before['right_pane_detail_count']) is int and before['right_pane_detail_count']==1 and
            before['right_pane_detail_hashes']==[missing] and
            before['right_pane_content_present'] is True and
            before['inline_detail_present'] is False and
            before['text_view_story_hash']==missing and
            before['text_view_detail_hash']==missing,
            'missing selected right-pane detail before refresh')
    unread_ok(before)
    conv=detail['converged']
    require(conv.get('timeout') is not True and conv['opening_feed'] is False and
            conv['opening_story'] is False and conv['inline_pending'] is False and
            conv['stories']==15 and conv['dom_rows']==15 and
            conv['page']==before['page'] and conv['generation']==before['generation']+1 and
            conv['feed_open_token']==conv['generation'], 'missing selected convergence')
    require(state['active_feed']==feed_id and
            'NB-layout-split' in state['layout'].split() and state['view']=='text' and
            state['preference']=='newest' and state['raw_preference']=='newest' and
            state['viewport']=={'w':1200,'h':844} and
            state['opening_feed'] is False and state['opening_story'] is False and
            state['opening_story_guard'] is False and state['inline_pending'] is False and
            state['page']==before['page'] and state['story_count']==15 and
            state['dom_rows']==15 and state['no_more_stories'] is True and
            state['active'] is None and state['active_selected'] is False and
            state['selected_count']==0 and state['selected_row_hash'] is None and
            state['missing_row'] is False and
            state['generation']==before['generation']+1 and
            state['token']==state['generation'] and
            state['feed_state'] and state['feed_state']['token']==state['token'] and
            state['feed_state']['restored'] is True and
            state['feed_state']['restore_pages']==before['page'],
            'missing selected desktop newest refresh state')
    require(state['text_pane_present'] is True and
            state['detail_present'] is False and state['detail_text_ok'] is False and
            state['detail_hash'] is None and state['target_detail_present'] is False and
            state['target_detail_visible'] is False and
            type(state['right_pane_detail_count']) is int and state['right_pane_detail_count']==0 and
            state['right_pane_detail_hashes']==[] and
            state['right_pane_content_present'] is False and
            state['inline_detail_present'] is False,
            'missing selected right-pane detail cleared after refresh')
    unread_ok(state)
    require(state['rows'][missing]==
            dict(in_collection=False,model_read=None,in_dom=False,dom_read=False),
            'missing selected row absent')
    for h in hashes:
        if h==missing: continue
        idx=hashes.index(h)
        require(state['rows'][h]==dict(in_collection=True,model_read=int(idx<=7),
                in_dom=True,dom_read=bool(idx<=7)), 'missing selected other rows')
    feed_req=[e for e in events if e['kind']=='request' and is_feed_event(e,feed_id)]
    feed_res=[e for e in events if e['kind']=='response' and is_feed_event(e,feed_id)]
    expected=list(range(1,before['page']+1))
    require(len(feed_req)==len(expected) and len(feed_res)==len(expected) and
            [event_page_number(e) for e in feed_req]==expected and
            [event_page_number(e) for e in feed_res]==expected and
            all(e.get('method')=='GET' and e.get('status')==200 for e in feed_res),
            'missing selected ordered page lists')
    for i,page_no in enumerate(expected):
        req,res=feed_req[i],feed_res[i]
        require(req['seq']<res['seq'] and res.get('request_seq')==req['seq'] and
                res.get('url')==req.get('url') and
                req.get('view_generation')==state['generation'] and
                req.get('feed_open_token')==state['token'] and
                req.get('active_feed')==str(feed_id) and
                res.get('view_generation')==state['generation'] and
                res.get('feed_open_token')==state['token'] and
                res.get('active_feed')==str(feed_id),
                'missing selected request/response identity')
    page2_res=next(e for e in feed_res if event_page_number(e)==2)
    require(isinstance(page2_res.get('stories'),list) and
            len(page2_res['stories'])==5 and
            missing not in [s['story_hash'] for s in page2_res['stories']],
            'missing selected filtered page 2 body')
    if 3 in expected:
        page3_res=next(e for e in feed_res if event_page_number(e)==3)
        require(isinstance(page3_res.get('stories'),list) and len(page3_res['stories'])==4,
                'missing selected page 3 body')
    if 4 in expected:
        page4_res=next(e for e in feed_res if event_page_number(e)==4)
        require(page4_res.get('stories')==[], 'missing selected page 4 empty tail')
    mark_events=[e for e in events if e['kind'] in ('request','response') and
                 (e['url'] or '').startswith('/reader/mark_story_hashes_as_read')]
    require(not any(any(h in (e.get('post_hashes') or [])+(e.get('response_hashes') or [])
                           for h in hashes) for e in mark_events),
            'missing selected mark-read events')
    require(detail['receipts']==[] and
            not any(e['kind']=='response' and e.get('status',200)>=400 for e in events),
            'missing selected no unexpected errors or receipts')
    prior_prefs=detail['prior_prefs']; prior=detail['prior_viewport']
    after=detail['after_restore']
    require(isinstance(prior_prefs,dict) and set(prior_prefs)=={'open_feed_action'} and
            isinstance(prior,dict) and set(prior)=={'width','height'} and
            type(prior['width']) is int and type(prior['height']) is int and
            isinstance(after,dict) and after.get('viewport')=={'w':prior['width'],'h':prior['height']} and
            after.get('raw_preference')==prior_prefs['open_feed_action'] and
            after.get('preference')==detail['prior_preference'],
            'missing selected viewport/preference isolation restore')
    server=detail['server']
    require(len(server)==2 and server[0]['status']==server[1]['status']==200 and
            server[0]['rows']==[[h,1] for h in hashes[:6]] and
            server[1]['rows']==[[hashes[6],1],[hashes[7],1]]+[[h,0] for h in hashes[8:12]],
            'missing selected server readback')


def verify_virtual_switch_detail(detail, case, result):
    feed_id=case['feed_id']; hashes=case['hashes']; unread=hashes[8:12]
    held=detail['held']; gap=detail['gap']; final=detail['final']
    require(held and held['status']==200 and len(held['story_hashes'])>0 and
            len(held['foreign_hashes'])>0, 'virtual held response')
    require(gap['active_feed']==feed_id and gap['model_feed_id']=='river:' and
            gap['opening_feed'] is True and gap['active'] is None and gap['selected_count']==0 and
            gap['story_count']==0 and gap['dom_rows']==0 and gap['page']==1 and
            gap['held_present']==[], 'virtual stale gap state')
    require(final['active_feed']==feed_id and final['model_feed_id']==feed_id and
            'NB-layout-split' in final['layout'].split() and final['view']=='text' and
            final['opening_feed'] is False and final['opening_story'] is False and
            final['opening_story_guard'] is False and final['inline_pending'] is False and
            final['active'] is None and final['selected_count']==0 and
            final['story_count']>=6 and final['dom_rows']>=6 and
            final['foreign_present']==[] and final['held_foreign_present']==[] and
            all(h.startswith(f'{feed_id}:') for h in final['collection_hashes']), 'virtual final view')
    for h in hashes[:8]:
        r=final['rows'][h]
        require(r['in_collection'] is True and r['model_read']==1 and r['dom_read'] is True,
                'virtual read rows')
    for h in unread:
        r=final['rows'][h]
        require(r['in_collection'] is True and r['model_read']==0 and r['dom_read'] is False,
                'virtual unread rows')
    require(detail['receipts']==[], 'virtual receipts')
    for e in detail['events']:
        if e['kind'] in ('request','response') and (e['url'] or '').startswith('/reader/mark_story_hashes_as_read'):
            seen=(e.get('post_hashes') or [])+(e.get('response_hashes') or [])
            require(not any(h in seen for h in unread), 'virtual unread mark event')
    server=detail['server']
    require(len(server)==2 and server[0]['status']==server[1]['status']==200 and
            server[0]['rows']==[[h,1] for h in hashes[:6]] and
            server[1]['rows']==[[hashes[6],1],[hashes[7],1]]+[[h,0] for h in hashes[8:12]],
            'virtual server')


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
    refresh_check='list: 1200px Split background refresh and same-feed reopen preserve selection and unread page 2'
    add('list',refresh_check)
    explicit_check='list: explicit desktop feed open still selects newest unread and persists it'
    add('list',explicit_check)
    guard_check='magazine: cancelled and superseded title scroll animation releases opening_story guard'
    add('magazine',guard_check)
    selected_unread_check='list: internal refresh preserves a selected unread article across model, list DOM, detail DOM and server'
    add('list',selected_unread_check)
    failure_check='list: failed feed open clears opening state and later feed open still works'
    add('list',failure_check)
    virtual_check='list: rapid virtual view switch discards stale responses without collection or read-state side effects'
    add('list',virtual_check)
    pagination_failure_check='list: pagination failure preserves reading restore, title animation ownership and later pages'
    add('list',pagination_failure_check)
    missing_selected_check='list: internal refresh missing the previously selected article clears selection without side effects'
    add('list',missing_selected_check)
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
            steps=detail['steps']
            require(detail['first']==first and before['top']==before['read']==0 and before['enabled'] is True and
                    before['loading'] is False and before['guarded'] is False and before['dom'] is False and
                    after['read']==1 and after['dom'] is True and after['top']>0 and
                    detail['failure'] is None and type(steps) is list and 1<=len(steps)<=6,
                    'missing real wheel scroll fixture or bounded steps')
            for step in steps:
                require(type(step['attempt']) is int and type(step['requested_delta']) is int and
                        step['requested_delta']>0 and 24<=step['delta']<=600 and
                        step['margin']>=8 and step['moved'] is True and
                        step['wheel_trusted'] is True and step['scroll_trusted'] is True and
                        step['after']['top']!=step['before']['top'] and
                        step['before']['later_row'] and step['after']['scroller'],
                        'wheel step input or displacement')
                require(any(e['kind']=='wheel' and e['trusted'] is True and e['delta']>0 and
                            e['read']==0 and e['enabled'] is True and e['top']==step['before']['top'] for e in step['events']) and
                        any(e['kind']=='scroll' and e['trusted'] is True and e['top']==step['after']['top'] and
                            e['enabled'] is True and e['loading'] is False and e['guarded'] is False and
                            e['read']==0 for e in step['events']), 'wheel step trusted events')
            reached_steps=[s for s in steps if s['after']['hit'] in hashes[1:] and
                           s['after']['point']['x']>=s['after']['row']['x'] and
                           s['after']['point']['x']<=s['after']['row']['right'] and
                           s['after']['point']['y']>=s['after']['row']['y'] and
                           s['after']['point']['y']<=s['after']['row']['bottom'] and
                           s['after']['rowTitle']]
            require(reached_steps and reached_steps[-1] is steps[-1] and
                    reached_steps[-1]['after']['top']>before['top'],
                    'wheel steps did not reach later row with geometry')
            hit_step=steps[-1]
            hit_event=hit_step.get('hit_event')
            require(hit_event and hit_event['kind']=='scroll' and hit_event['trusted'] is True and
                    hit_event['top']!=hit_step['before']['top'] and hit_event['hit'] in hashes[1:] and
                    hit_event['row'] and hit_event['point'] and
                    hit_event['point']['x']>=hit_event['row']['x'] and
                    hit_event['point']['x']<=hit_event['row']['right'] and
                    hit_event['point']['y']>=hit_event['row']['y'] and
                    hit_event['point']['y']<=hit_event['row']['bottom'] and
                    hit_event['enabled'] is True and hit_event['loading'] is False and
                    hit_event['guarded'] is False and hit_event['read']==0 and hit_event['dom'] is False and
                    hit_step.get('hit_pre_read')==0 and hit_step.get('hit_pre_dom') is False and
                    hit_step.get('after_read')==1 and hit_step.get('after_dom') is True and
                    hit_step['after']['read']==1 and hit_step['after']['dom'] is True,
                    'wheel hit must record pre-read unread state then post-read transition')
            require(any(w['kind']=='wheel' and w['trusted'] is True and w['delta']>0 and w['read']==0 and w['enabled'] is True and
                        e['kind']=='scroll' and e['trusted'] is True and before['at']<=w['at']<=e['at']<=after['at'] and
                        e['top']>0 and e['hit'] in hashes[1:] and e['enabled'] is True and e['loading'] is False and
                        e['guarded'] is False and e['read']==0 and e['row'] and e['point'] and
                        e['point']['x']>=e['row']['x'] and e['point']['x']<=e['row']['right'] and
                        e['point']['y']>=e['row']['y'] and e['point']['y']<=e['row']['bottom']
                        for i,w in enumerate(events) for e in events[i+1:]),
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
                geo=detail.get('geometry') or {}
                gb,ga=geo.get('before'),geo.get('after')
                require(before['width']==390 and before['phone'] is True and start['width']==after['width']==650 and
                        start['phone'] is after['phone'] is False and start['rebuilt'] is after['rebuilt'] is True and
                        inputs==[] and abs(move['amount'])>=16 and move['end']==start['top']+move['amount'] and
                        any(e['rebuilt'] is True and e['width']==650 and e['top']==move['end'] and
                            start['at']<=move['at']<=e['at'] for e in reached) and
                        after['read']==0 and after['dom'] is False and receipt is None and
                        not any(first in r['request_hashes']+r['response_hashes'] for r in marks),
                        'missing post-rebuild move without input or unread state changed')
                require(gb and ga and gb['width']==390 and ga['width']==650 and
                        gb['row'] and ga['row'] and ga['row']['w']>gb['row']['w'] and
                        gb['scroller'] and ga['scroller'] and ga['scroller']['w']>gb['scroller']['w'] and
                        gb['row_connected'] is True and gb['old_row_connected'] is True and
                        gb['row_replaced'] is False and ga['row_connected'] is True and
                        ga['old_row_connected'] is False and ga['row_replaced'] is True and
                        gb['firstLine'] and ga['firstLine'] and ga['firstLine']['w']>gb['firstLine']['w'] and
                        move.get('geometry') and move['geometry']['width']==650 and
                        move['geometry']['row'] and move['geometry']['row']['w']==ga['row']['w'],
                        'missing real 620px reflow rebuild geometry')
            values=[1,1,1,1,0,0] if keyboard else [0,1,1,1,1,0]
            require(detail['server']==dict(url=f"/reader/feed/{case['feed_id']}?page=1&order=newest&read_filter=all",
                        status=200,rows=[[h,v] for h,v in zip(hashes[:6],values)]),'selected scroll readback mismatch')
        if name==refresh_check:
            case=next(s for s in result['scenarios'] if s['label']==label)
            hashes=case['hashes']
            require(detail['feedId']==case['feed_id'] and detail['selected_hash']==hashes[2] and
                    detail['viewport']=={'w':1200,'h':844} and detail['layout']=='NB-layout-split' and
                    detail['view']=='text' and detail['unread_targets']==hashes[7:12] and
                    all(v is True for v in detail['refresh_ok'].values()) and
                    all(v is True for v in detail['reopen_ok'].values()), 'refresh summary')
            verify_refresh_phase(detail['refresh'], case['feed_id'], hashes, True)
            verify_refresh_phase(detail['reopen'], case['feed_id'], hashes, False)
        if name==explicit_check:
            case=next(s for s in result['scenarios'] if s['label']==label)
            verify_explicit_detail(detail, case, result)
        if name==guard_check:
            case=next(s for s in result['scenarios'] if s['label']==label)
            verify_guard_detail(detail, case, result)
        if name==selected_unread_check:
            case=next(s for s in result['scenarios'] if s['label']==label)
            verify_selected_unread_detail(detail, case, result)
        if name==failure_check:
            case=next(s for s in result['scenarios'] if s['label']==label)
            verify_failure_recovery_detail(detail, case, result)
        if name==virtual_check:
            case=next(s for s in result['scenarios'] if s['label']==label)
            verify_virtual_switch_detail(detail, case, result)
        if name==pagination_failure_check:
            case=next(s for s in result['scenarios'] if s['label']==label)
            verify_pagination_failure_detail(detail, case, result)
        if name==missing_selected_check:
            case=next(s for s in result['scenarios'] if s['label']==label)
            verify_missing_selected_detail(detail, case, result)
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
    require([g.get('id') for g in result['synthetic_http']]==
            ['list:failed_feed_open_page1','list:pagination_failure_page2','list:pagination_failure_page3'],
            'synthetic HTTP evidence scope')
    require(not required,'missing required checks')


def verify_png_scope(result, evidence, errors):
    scenarios=result.get('scenarios') if isinstance(result.get('scenarios'),list) else []
    failing_labels={s.get('label') for s in scenarios
                    if isinstance(s,dict) and s.get('label') in EXPECTED_FEED_LABELS and s.get('ok') is not True}
    allowed_failure={f'failure-{label}.png' for label in failing_labels}
    try:
        actual_pngs={str(p.relative_to(evidence)) for p in evidence.rglob('*') if p.suffix.lower()=='.png'}
    except OSError as error:
        errors.append('frame_scope:'+type(error).__name__)
        actual_pngs=set()
    for name in sorted(actual_pngs & allowed_failure):
        failure_path=evidence/name
        if failure_path.parent.resolve()!=evidence.resolve() or not failure_path.is_file() or failure_path.is_symlink():
            errors.append('failure_png_path:'+name)
        else:
            png_errors=[]
            check_png(failure_path,png_errors)
            for png_error in png_errors:
                errors.append('failure_'+png_error)
    require(actual_pngs-allowed_failure==set(REQUIRED_SCREENSHOTS) and
            allowed_failure<=actual_pngs,'27 PNG scope')
    return actual_pngs


def verify_frames(result,evidence,errors=None):
    frame_errors=[] if errors is None else errors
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
    try:
        verify_png_scope(result, evidence, frame_errors)
    except (KeyError,TypeError,ValueError,OSError) as error:
        frame_errors.append('frame_scope:'+str(error))
    try:
        frames_list=result.get('frames') if isinstance(result.get('frames'),list) else []
        require(len(spec)==61 and len(frames_list)==len(spec),'frame count scope')
    except (KeyError,TypeError,ValueError,OSError) as error:
        frame_errors.append('frame_scope:'+str(error))
    if not isinstance(result.get('frames'),list):
        frame_errors.append('frame_scope:frames not list')
    anchors={}; seen=set()
    for item in result['frames']:
        meta=item.get('meta') if isinstance(item,dict) else {}
        label=meta.get('label') if isinstance(meta,dict) else None
        stage=meta.get('stage') if isinstance(meta,dict) else None
        try:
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
        except (KeyError,TypeError,ValueError,IndexError,StopIteration,OverflowError,AttributeError,OSError) as error:
            frame_errors.append(f'frame:{label}:{stage}:{type(error).__name__}:{error}')
    try:
        require(not spec and len(result['negatives'])==8 and len(result['dot'])==6 and [(l['label'],l['stage']) for l in result['late']]==
                [(l,s) for l in ('list','magazine') for s in ('rapid','late')],'missing stage')
    except (KeyError,TypeError,ValueError) as error:
        frame_errors.append('frame_stage:'+str(error))
    for late in result['late']:
        try:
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
        except (KeyError,TypeError,ValueError,IndexError,StopIteration,OverflowError,AttributeError) as error:
            frame_errors.append(f'frame_late:{late.get("label")}:{late.get("stage")}:{type(error).__name__}:{error}')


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
        elif any(k in case for k in ('ask_failure','text_failure','failure_shot','screenshot_error','error',
                                     'error_cause','failure_diagnostic')):
            errors.append('contradictory_scenario_failure:'+label)
        if 'error' in case or 'failure_diagnostic' in case:
            try:
                require(isinstance(case.get('error'), str) and 0 < len(case['error']) <= 600,
                        'scenario error summary bound')
                require(isinstance(case.get('error_cause'), str) and len(case['error_cause']) <= 600,
                        'scenario error cause bound')
                failure = case.get('failure_diagnostic')
                require(isinstance(failure, dict) and
                        set(failure) == {'schema','kind','summary','cause','diagnostic','bounded_chars'} and
                        failure.get('schema') == 'rc2-astra.failure_diagnostic.v1' and
                        isinstance(failure.get('kind'), str) and 0 < len(failure['kind']) <= 80 and
                        isinstance(failure.get('summary'), str) and failure['summary'] == case['error'] and
                        isinstance(failure.get('cause'), str) and len(failure['cause']) <= 600 and
                        isinstance(failure.get('diagnostic'), dict) and
                        type(failure.get('bounded_chars')) is int and
                        0 < failure['bounded_chars'] <= 24000 and
                        len(json.dumps(failure, sort_keys=True, separators=(',',':'), ensure_ascii=False)) <= 24000,
                        'scenario failure diagnostic structure and bound')
            except (AssertionError, TypeError, ValueError):
                errors.append('bad_scenario_failure_diagnostic:'+label)


def rtl_language_binding_ok(binding, rtl_typ):
    if not isinstance(binding,dict) or not isinstance(rtl_typ,dict):
        return False
    if not (binding.get('ok') is True and
            binding.get('configured_fallback')=='zh-hans' and
            binding.get('expected_fallback')=='zh-hans' and
            binding.get('locale')=='ar-SA' and binding.get('expected_locale')=='ar-SA' and
            rtl_typ.get('locale')=='ar-SA' and rtl_typ.get('expected_locale')=='ar-SA' and
            binding.get('document_lang')=='ar' and binding.get('document_dir')=='rtl' and
            isinstance(binding.get('catalog'),str) and
            binding.get('catalog')==rtl_typ.get('catalog') and
            binding['catalog'].startswith('/jsi18n/ar/') and
            binding.get('catalog_language')=='ar' and
            binding.get('actual_prefix') in ('今天，','昨天，') and
            binding.get('expected_prefix') in ('今天，','昨天，') and
            binding.get('actual_prefix')==binding.get('expected_prefix') and
            binding.get('prefix_matches') is True and
            isinstance(binding.get('published_text'),str) and
            binding['published_text'].startswith(binding['expected_prefix']) and
            isinstance(binding.get('expected_text'),str) and
            isinstance(binding.get('published_normalized'),str) and
            isinstance(binding.get('expected_normalized'),str) and
            binding.get('normalized_matches') is True and
            binding['published_normalized']==normalized(binding['published_text']) and
            binding['expected_normalized']==normalized(binding['expected_text']) and
            binding['published_normalized']==binding['expected_normalized'] and
            type(binding.get('days_ago')) is int and binding['days_ago'] in (0,1) and
            isinstance(binding.get('tested_utc_day'),str) and
            isinstance(binding.get('timestamp_day'),str)):
        return False
    return True


def rtl_published_frame_ok(binding, rtl_typ, case, frame):
    if not rtl_language_binding_ok(binding, rtl_typ) or not isinstance(case,dict) or not isinstance(frame,dict):
        return False
    meta=frame.get('meta') or {}
    if meta.get('label')!='rtl' or meta.get('stage')!='rtl-text-open':
        return False
    inventory=(frame.get('before') or {}).get('inventory') or []
    pub_item=next((i for i in inventory if i.get('kind')=='published'),None)
    if not pub_item or not isinstance(pub_item.get('text'),str):
        return False
    hashes=case.get('hashes')
    if not isinstance(hashes,list) or len(hashes)<2:
        return False
    expected_pub=fixture_text(case,hashes[1],'published',-1)
    return (normalized(binding.get('published_text',''))==normalized(pub_item['text']) and
            normalized(binding.get('published_text',''))==normalized(expected_pub) and
            normalized(binding.get('expected_text',''))==normalized(expected_pub))


def verify_scenarios(result, evidence, errors, include_checks=True):
    scenarios = result['scenarios']
    try:
        verify_scenario_records(scenarios, evidence, errors)
    except (KeyError,TypeError,ValueError,OSError) as error:
        errors.append('scenario_records:'+type(error).__name__+':'+str(error))
    for case in scenarios:
        label=case.get('label')
        try:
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
                expected_locale='ar-SA' if label=='rtl' else 'zh-CN'
                if (t.get('ok') is not True or t.get('status') != 200 or t.get('catalog_status') != 200 or
                    any(t.get(k) != language for k in ('lang','preference','language','detected','resolved','catalog_language')) or
                    t.get('server_fallback_language') != 'zh-hans' or
                    t.get('expected_fallback_language') != 'zh-hans' or
                    t.get('locale') != expected_locale or t.get('expected_locale') != expected_locale or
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
        except (KeyError,TypeError,ValueError,IndexError,AttributeError) as error:
            errors.append(f'scenario:{label}:{type(error).__name__}:{error}')
    try:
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
        binding=rtl.get('language_binding') or {}
        rtl_assets=next((a for a in result['assets'] if a.get('label')=='rtl'),{})
        rtl_typ=rtl_assets.get('typography') or {}
        if not rtl_language_binding_ok(binding,rtl_typ):
            errors.append('bad_rtl_language_binding')
        rtl_case=next((s for s in scenarios if s.get('label')=='rtl'),None)
        rtl_frame=next((f for f in (result.get('frames') or []) if
                        isinstance(f,dict) and (f.get('meta') or {}).get('label')=='rtl' and
                        (f.get('meta') or {}).get('stage')=='rtl-text-open'),None)
        if not rtl_case or not rtl_frame:
            errors.append('missing_rtl_published_frame')
        elif not rtl_published_frame_ok(binding,rtl_typ,rtl_case,rtl_frame):
            errors.append('bad_rtl_published_frame_binding')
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
    except (KeyError,TypeError,ValueError,IndexError,AttributeError) as error:
        errors.append('scenario_globals:'+type(error).__name__+':'+str(error))
    for case in scenarios:
        label=case.get('label')
        try:
            feed=case['feed_id']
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
        except (KeyError,TypeError,ValueError,IndexError,AttributeError) as error:
            errors.append(f'scenario_read:{label}:{type(error).__name__}:{error}')
    try:
        verify_frames(result,evidence,errors)
    except (KeyError,TypeError,ValueError,IndexError,StopIteration,OverflowError,AttributeError,OSError) as error:
        errors.append('frames:'+type(error).__name__+':'+str(error))
    if include_checks:
        try:
            verify_checks(result)
        except (KeyError,TypeError,ValueError,IndexError,StopIteration,OverflowError,AttributeError) as error:
            errors.append('checks:'+type(error).__name__+':'+str(error))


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
    diagnostics = None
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
                # Keep strict validation failed, but still emit independent
                # per-scenario/per-frame diagnostics so one failed assertion or
                # frame cannot hide the remaining contract errors.
                diagnostics = []
                verify_scenarios(result, evidence, diagnostics, include_checks=False)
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
    if diagnostics is not None:
        payload["diagnostics"] = diagnostics
    (evidence / "evidence-verification.json").write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0 if not errors else 1


if __name__ == "__main__":
    if sys.argv[1:] == ['--cleanup-contract']:
        raise SystemExit(cleanup_contract())
    raise SystemExit(main())
