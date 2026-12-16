import json, glob, os, re, time, collections, sys
sys.path.insert(0,'')
root=os.path.expanduser('~/.claude/projects'); cut=time.time()-30*86400
files=[f for f in glob.glob(root+'/*/*.jsonl') if os.path.getmtime(f)>cut]
APPROVAL=re.compile(r'^\s*(s|sim|ok|okay|yes|y|vai|segue|pode|pode seguir|manda|bora|continua|continue|prossiga|siga|faz|faça|isso|perfeito|beleza|go|1|2|3|a|b|opção \w|sim,? (pode|segue|vai|faz|faça|manda)[^\n]{0,40})[\s.!]*$',re.I)
def utext(m):
    c=m.get('content')
    if isinstance(c,str): return c
    if isinstance(c,list):
        if any(isinstance(b,dict) and b.get('type')=='tool_result' for b in c): return None
        return '\n'.join(b.get('text','') for b in c if isinstance(b,dict) and b.get('type')=='text')
def last_q(t):
    qs=[s for s in re.split(r'(?<=[?])\s|\n',t) if '?' in s]
    return qs[-1] if qs else ''
appr=0; commitq=0; optq=0; noq=0; aq_tool=0; login_ctx=[]
for f in files:
    prev=None
    for line in open(f,errors='ignore'):
        try: e=json.loads(line)
        except: continue
        if e.get('type')=='assistant' and not e.get('isSidechain'):
            for b in e.get('message',{}).get('content',[]):
                if isinstance(b,dict) and b.get('type')=='tool_use' and b.get('name')=='AskUserQuestion': aq_tool+=1
            t='\n'.join(b.get('text','') for b in e.get('message',{}).get('content',[]) if isinstance(b,dict) and b.get('type')=='text')
            if t.strip(): prev=t
        elif e.get('type')=='user' and not e.get('isMeta') and not e.get('isSidechain'):
            t=utext(e.get('message',{}))
            if not t or t.startswith('<') or prev is None: continue
            t=t.strip()
            if APPROVAL.match(t):
                appr+=1; q=last_q(prev)
                if not q: noq+=1
                elif re.search(r'\b(commit|commito|commitar|push|deploy|subo pra produção|publico)',q,re.I): commitq+=1
                elif re.search(r'qual|prefere|escolhe|\bou\b',q,re.I): optq+=1
            if re.match(r'^(logado|loguei|logou|já loguei|logged)',t,re.I): login_ctx.append(prev.strip()[-220:].replace('\n',' '))
            prev=None
print(f'aprovações: {appr} | pergunta de commit/push/deploy: {commitq} ({100*commitq/appr:.0f}%) | escolha: {optq} ({100*optq/appr:.0f}%) | sem pergunta explícita (ex. continua): {noq} ({100*noq/appr:.0f}%)')
print('AskUserQuestion usados em 30d:', aq_tool)
print('--- contexto antes de "logado/loguei" (', len(login_ctx), '):')
for c in login_ctx[:12]: print(' •', c)
