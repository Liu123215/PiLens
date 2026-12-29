"""Local Pi Workbench bridge. Never expose its credential or proxy user URLs."""
import http.client
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import threading
import time
import unicodedata

ROOT = Path.home()/'.local/share/pi-workbench'
ORIGIN = 'http://127.0.0.1:8092'
LOCK = threading.Lock()
ACTIONS = {
    'fan_auto': ('恢复风扇自动温控', '交回系统温控，实际转速可能需要几秒才会变化。'),
    'restart_wb': ('重新启动个人工作台', '设备面板将短暂断开，保留已保存的风扇模式。'),
    'clear_cache': ('释放系统可回收缓存', '不会结束进程。下次读取程序和模型可能变慢。'),
    'updates': ('检查系统更新', '从已配置的软件源刷新索引，不安装软件包。'),
    'upgrade': ('安装系统软件包更新', '请先备份，保持供电。安装过程中请勿关机。'),
    'reboot': ('重启树莓派整机', '保存工作后再继续。所有远程会话将断开。'),
    'poweroff': ('关闭树莓派整机', '会断开远程连接，关机后需要现场重新开机。')}
PHRASES={'upgrade':'安装更新','reboot':'重启树莓派','poweroff':'关闭树莓派'}
READS={'fan_read','summary','diagnose','devices','jobs','updates_read','network'}
WRITES={'fan','memory/clear','power','update'}
PATHS=WRITES | {'status','diagnostics','v3/overview','network'}

def request(path, body=None):
    if path not in PATHS or (body is not None and path not in WRITES):
        raise ValueError('不支持该设备操作')
    try:
        with os.fdopen(os.open(ROOT/'access-token',os.O_RDONLY|os.O_NOFOLLOW)) as f:
            info=os.fstat(f.fileno())
            if info.st_uid!=os.getuid() or info.st_mode & 0o077 or not stat.S_ISREG(info.st_mode):
                raise ValueError('个人工作台访问文件属主或读写权限异常')
            credential=f.read(256).strip()
    except OSError:
        raise ValueError('无法读取个人工作台访问文件，请尝试重新启动个人工作台') from None
    if not re.fullmatch(r'[A-Za-z0-9_-]{24,128}',credential):
        raise ValueError('个人工作台访问文件格式异常')
    conn=http.client.HTTPConnection('127.0.0.1',8092,timeout=36 if path=='memory/clear' else 8)
    try:
        conn.request('POST' if body is not None else 'GET','/api/'+path,
                     body=json.dumps(body) if body is not None else None,
                     headers={'Cookie':'pi_workbench='+credential,'Origin':ORIGIN,'Content-Type':'application/json'})
        r=conn.getresponse()
        if r.status==401:raise ValueError('个人工作台认证已失效，请重启个人工作台后再试')
        if r.status==403:raise ValueError('个人工作台拒绝了本机请求，请检查来源与权限')
        if r.status>=300 and r.status<400:raise ValueError('个人工作台地址异常，已拒绝跳转')
        d=json.loads(r.read(1048576))
        if not isinstance(d,dict):raise ValueError('个人工作台接口版本不匹配')
        if r.status!=200 or d.get('error'):
            raise ValueError(str(d.get('error') or '设备操作未完成')[:200].replace(credential,'[隐藏]'))
        return d
    except (OSError,http.client.HTTPException,json.JSONDecodeError):
        raise ValueError('个人工作台没有正常响应。先点「重连工作台」，然后刷新设备状态。') from None
    finally:conn.close()

def fan():
    try:
        d=request('fan')
        return {k:d.get(k) for k in ('available','controllable','mode','target_percent','percent','rpm','safety_override','notice')}
    except ValueError as e:return {'error':str(e),'controllable':False}

def fan_line(f):
    if f.get('error'):return f['error']
    if f.get('available') is False:return '未检测到受支持的风扇，无法读取转速。'
    mode='手动 '+str(f.get('target_percent'))+'%' if f.get('mode')=='manual' else '自动温控'
    speed='暂未读到转速' if f.get('rpm') is None else str(f['rpm'])+' RPM'
    return '风扇 · '+mode+'，实际 PWM '+str(f.get('percent'))+'%，'+speed+('。高温保护正在接管' if f.get('safety_override') else '')

def inventory():
    groups={'摄像头':'video0','通用引脚':'gpiochip*','串口':'ttyAMA*','I²C':'i2c-*','SPI':'spidev*','音频':'snd/controlC*','麦克风输入':'snd/pcm*c'}
    lines=[]
    for name,pat in groups.items():
        paths=list(Path('/dev').glob(pat))
        n=sum(os.access(p,os.R_OK|os.W_OK) for p in paths)
        lines.append(name+' · '+(f'{n}/{len(paths)} 个节点可读写' if paths else '未发现设备节点'))
    return '\n'.join(lines)+'\n节点权限不代表已连接对应的外设。'

def overview(s):
    f=fan()
    return (f"CPU {s['temp']} °C · 负载 {s['load']}\n可用内存 {s['ram']}/{s['total']} GiB · 剩余存储 {s['disk']}/{s['size']} GiB\n"
            f"PiLens {s['web']} · Gemma {s['ai']} · 摄像头{s['camera']}\n"+fan_line(f))

def issues(s,q=''):
    report=[overview(s)]
    choices=[]
    if s['ai']!='active':
        report.append('Gemma 未运行，可以重新启动模型服务。')
        choices.append('restart_ai')
    if s['ram']<0.8:report.append('可用内存较少，建议检查占用进程，暂停不需要的推理任务。')
    if s['disk']<5:report.append('存储空间紧张，先将备份转移到独立存储。')
    if s['temp']>=70:report.append('温度偏高，检查通风与散热器，不要降低转速。')
    try:
        data=request('v3/overview')
        power=data.get('power',{})
        if power.get('undervoltage'):report.append('检测到欠压，请检查电源与供电线。')
        if power.get('throttled'):report.append('系统当前有限频，请检查供电和温度。')
        f=fan()
        if f.get('error') or not f.get('controllable'):
            report.append('风扇控制不可用，请检查风扇连接与控制助手。')
            choices.append('restart_wb')
        elif f.get('mode')=='manual' and not f.get('rpm'):
            report.append('手动模式下未读到转速，请检查风扇接线或切回自动温控。')
            choices.append('fan_auto')
        if request('status').get('reboot_required'):report.append('系统提示需要重启，请先保存工作。')
        if len(report)==1:report.append('本次检查未发现服务、供电、温度、风扇或剩余空间告警。')
    except ValueError as e:
        report.append(str(e))
        choices.append('restart_wb')
    if re.search('摄像头|相机|camera',q,re.I):
        report.append({'待机':'相机节点存在，目前空闲。请先用「识别一次」试拍，若仍失败，可重启 PiLens。','使用中':'相机正在使用，请先关闭其他相机客户端。','未发现':'未检测到相机节点，关机断电后再检查排线。'}.get(s['camera'],'请检查相机连接。'))
        if s['camera']=='待机':choices.append('restart_web')
    if re.search('模型|推理|gemma|聊天',q,re.I):
        if s['ai']=='active':
            report.append('服务进程仍在运行。首次推理或看图可能超过一分钟；如果持续无响应，可以重启模型。')
            choices.append('restart_ai')
    if re.search('风扇|风速|fan',q,re.I):
        f=s.get('fan',{})
        if f.get('mode')=='auto' and not f.get('rpm'):
            report.append('自动温控下低温停转可能正常。可短暂设为 60% 验证，再恢复自动。')
            if f.get('controllable') and s['temp']<65:choices.append('fan_60')
        elif f.get('rpm'):
            report.append('风扇测速有读数。若手动档噪声过大，可恢复自动温控。')
            if f.get('mode')=='manual':choices.append('fan_auto')
    return '\n'.join(report),list(dict.fromkeys(choices))

def read(action,s):
    if action=='fan_read':return fan_line(fan())+f"\n当前 CPU 温度 {s['temp']} °C。"
    if action=='summary':return overview(s)
    if action=='devices':return inventory()
    if action=='jobs':
        rows=request('diagnostics').get('processes',[])[:6]
        return 'CPU 占用靠前的进程\n'+'\n'.join(f"{p['name'][:32]} · CPU {p['cpu']}% · 内存 {p['memory']}%" for p in rows)
    if action=='updates_read':
        d=request('update')['system']
        return '系统更新 · '+d['state']+' · '+d['message']
    if action=='network':
        n=request('network').get('interfaces',[])
        return '网络接口（不显示地址）\n'+'\n'.join(str(x.get('name','接口'))+' · '+str(x.get('state',x.get('operstate','已枚举'))) for x in n)
    return issues(s)[0]

def describe(action):
    if not isinstance(action,str):raise ValueError('无效的设备操作')
    m=re.fullmatch(r'fan_([0-9]{2,3})',action)
    if m:
        n=int(m[1])
        if not 30<=n<=100:raise ValueError('风扇范围为 30% 到 100%')
        return f'把风扇设为手动 {n}%','修改 PWM 占空比并保存。高温保护优先，转速以设备读数为准。'
    if action not in ACTIONS:raise ValueError('未知的设备操作')
    return ACTIONS[action]

def guard_updates():
    if any(v.get('state')=='running' for v in request('update').values() if isinstance(v,dict)):
        raise ValueError('已有更新任务运行中，请等待完成。')

def execute(action):
    describe(action)
    if not LOCK.acquire(False):raise ValueError('设备操作正在执行，请稍后重试')
    try:
        if action.startswith('fan_'):
            auto=action=='fan_auto'
            data={'mode':'auto'} if auto else {'mode':'manual','percent':int(action[4:])}
            request('fan',data)
            time.sleep(2.3)
            f=fan()
            if f.get('mode')!=data['mode'] or (not auto and f.get('target_percent')!=data['percent']):
                raise ValueError('风扇设置未通过读回验证，请刷新检查')
            if not auto and not f.get('safety_override') and f.get('percent')!=data['percent']:
                raise ValueError('目标已写入，但实际 PWM 尚未匹配。'+fan_line(f))
            return '已读回设备设置。\n'+fan_line(f)
        if action=='restart_wb':
            try:guard_updates()
            except ValueError as e:
                if '运行中' in str(e):raise
            if subprocess.run(['systemctl','--user','restart','pi-workbench.service'],timeout=20,capture_output=True).returncode:
                raise ValueError('无法启动个人工作台服务')
            for _ in range(12):
                time.sleep(.5)
                f=fan()
                if not f.get('error'):return '个人工作台已重新连接。\n'+fan_line(f)
            raise ValueError('工作台启动后暂未通过接口检查')
        if action=='clear_cache':
            r=request('memory/clear',{})
            return '已释放可回收缓存。可用内存从 %.2f 变为 %.2f GiB。'%(r['before']/2**30,r['after']/2**30)
        guard_updates()
        if action in ('updates','upgrade'):
            request('update',{'target':'system','action':'check' if action=='updates' else 'install'})
            for _ in range(12):
                time.sleep(1)
                d=request('update')['system']
                if d['state']!='running':break
            if d['state']=='error':raise ValueError(d['message'])
            return d['message']+('。稍后可问“更新进度”。' if d['state']=='running' else '')
        if action in ('poweroff','reboot'):
            if subprocess.run(['fuser','/dev/video0'],capture_output=True).returncode==0:raise ValueError('摄像头正在使用，先停止摄像头。')
            request('power',{'action':action})
            return '电源请求已提交，连接可能随即中断。'
        raise ValueError('不支持该操作')
    finally:LOCK.release()

def number(t):
    if t.isdigit():return int(t)
    if t=='一百':return 100
    if not re.fullmatch(r'[一二两三四五六七八九]?十[一二三四五六七八九]?',t):return -1
    a,b=t.replace('两','二').split('十')
    digits='零一二三四五六七八九'
    return (digits.index(a) if a else 1)*10+(digits.index(b) if b else 0)

def route(q):
    t=unicodedata.normalize('NFKC',q).lower().strip()
    t=re.sub(r'\s+',' ',t)
    # Limit phonetic corrections to explicit speed targets. The UI shows the raw transcript.
    t=re.sub(r'(?:[分风峰丰][扇删善衫])(?=\s*(?:调到|掉到|设为|设置为)\s*(?:百分之|[0-9]+\s*%))','风扇',t)
    if re.search(r'(?<!识)别(?!的)|不要|不用|禁止|取消|不想|先不|不许|不要|不需要|不必|不调|不重启|不关机|don.t|do not|never|cancel',t):return 'cancel'
    if re.search(r'风扇|风速|散热扇|\bfan\b|pwm|转速',t):
        if re.search(r'怎么回事|故障|不转|失灵|没反应|不能|坏了|异常|排查|调不了|太吵|不工作|权限|噪音|有问题',t):return 'diagnose'
        if re.search(r'为什么|为啥|建议|解释|分析',t):return 'advice'
        if re.search(r'如果|假如|怎么调|如何|该不该|合适吗|能否|what if|how to',t):return 'advice'
        if re.search(r'现在.*多少|当前.*多少|查看|读取|查询|几转|多少转|what is|show|check|是否|是不是|了吗|吗[?。]?$',t):return 'fan_read'
        if re.search(r'自动|auto',t):
            if re.search('关闭自动|取消自动|还是|或者|是否|现在|目前|[0-9]',t):return 'fan_read'
            return 'fan_auto'
        t=re.sub(r'([三四五六七八九十3-9])\s*成',lambda m:str(('零一二三四五六七八九十'.index(m[1]) if not m[1].isdigit() else int(m[1]))*10),t)
        t=re.sub(r'调[高低]到|增[加大]到|降低到','调到',t)
        if re.search(r'(调|开)?(快|高|大)一?点|加速一点|speed up',t):return 'fan_up'
        if re.search(r'(调|开)?(慢|低|小)一?点|减速一点|slow down',t):return 'fan_down'
        if re.search(r'全速|最大|拉满|max|full speed',t):return 'fan_100'
        if re.search(r'最低|最小|minimum',t):return 'fan_30'
        nums=re.findall(r'[0-9]+|[一二两三四五六七八九十百]+',re.sub(r'一下|百分之|风扇一档','',t))
        if not nums and not re.search(r'关闭|关掉|停转|调大|调小|调高|调低|快点|慢点|加速|减速',t):return 'fan_read'
        if len(nums)!=1 or re.search(r'负|[-+.]\s*\d|度|rpm|转每分|加大|增加|降低|减少|调高|调低',t):return 'fan_help'
        n=number(nums[0])
        return 'fan_'+str(n) if 30<=n<=100 else 'fan_help'
    for action,pattern in (
        ('updates_read',r'更新进度|更新结果|更新状态|update status'),
        ('network',r'网卡|网络状态|网络接口|network status'),
        ('devices',r'设备权限|有哪些设备|设备列表|外设|硬件接口|列出设备|查看(一下)?设备(?!状态)|管理设备|gpio|spi\b|i2c|串口|麦克风设备'),
        ('jobs',r'进程|谁在占|占用最高|top processes'),
        ('diagnose',r'故障|排查|诊断|异常|不工作|连不上|用不了|没反应|无响应|没响应|打不开|卡顿|修复|健康检查|体检|troubleshoot|diagnose|(?:设备|树莓派|系统).*问题'),
        ('restart_wb',r'(重启|重连|启动|恢复).*(个人工作台|设备工作台|workbench)|restart.*workbench'),
        ('reboot',r'^(?:请|帮我|请帮我)?重启(?:树莓派|整机|系统|这台树莓派)[。!！]?$|^reboot(?: the pi)?$'),
        ('poweroff',r'^(?:请|帮我|请帮我)?(?:关机|关闭树莓派|关闭整机)[。!！]?$|^power off$'),
        ('clear_cache',r'(清理|释放|清空).*(缓存|内存)|clear cache'),
        ('upgrade',r'^(?:请|帮我)?(?:安装系统更新|升级系统软件包|执行系统升级)[。!！]?$'),
        ('updates',r'检查.*更新|查询.*更新|有.*更新吗|check.*updates'),
        ('summary',r'设备状态|系统状态|检查.*状态|查看.*温度|多少内存|剩余空间|cpu温度|运行情况|多少度|system status')):
        if re.search(pattern,t):return action
    return None
