import json, glob, os, re, time, collections
root = os.path.expanduser('~/.claude/projects')
cut = time.time() - 30*86400
files = [f for f in glob.glob(root+'/*/*.jsonl') if os.path.getmtime(f) > cut]
APPROVAL = re.compile(r'^\s*(s|sim|ok|okay|okey|yes|y|vai|segue|pode|pode seguir|manda|manda ver|bora|continua|continue|prossiga|siga|faz|faça|isso|perfeito|beleza|blz|show|go|1|2|3|a|b|opção \w|sim,? (pode|segue|vai|faz|faça|manda)[^\n]{0,40})[\s.!]*$', re.I)
def text_of(m):
    c = m.get('content')
    if isinstance(c, str): return c
    if isinstance(c, list):
        if any(b.get('type')=='tool_result' for b in c if isinstance(b,dict)): return None
        return '\n'.join(b.get('text','') for b in c if isinstance(b,dict) and b.get('type')=='text')
    return None
stats = collections.Counter(); short = collections.Counter(); lens=[]; asks=[]
for f in files:
    prev_assist = None
    try:
        for line in open(f, errors='ignore'):
            try: e = json.loads(line)
            except: continue
            t = e.get('type')
            if t == 'assistant':
                m = e.get('message',{})
                txt = '\n'.join(b.get('text','') for b in m.get('content',[]) if isinstance(b,dict) and b.get('type')=='text')
                if txt.strip(): prev_assist = txt
            elif t == 'user' and not e.get('isMeta') and not e.get('isSidechain'):
                txt = text_of(e.get('message',{}))
                if not txt or txt.startswith('<') or 'tool_use_id' in txt or txt.startswith('Caveat:'): continue
                if prev_assist is None: continue  # primeiro prompt da sessão
                txt = txt.strip()
                stats['total'] += 1
                lens.append(len(txt))
                if APPROVAL.match(txt):
                    stats['aprovacao_curta'] += 1; short[txt.lower()[:30]] += 1
                    if len(asks) < 400: asks.append(prev_assist.strip()[-160:].replace('\n',' '))
                elif len(txt) <= 60: stats['curta_outra(<=60)'] += 1
                else: stats['instrucao_longa'] += 1
                prev_assist = None
    except Exception as ex: pass
print('sessões(30d):', len(files))
for k,v in stats.most_common(): print(f'{k}: {v} ({100*v/stats["total"]:.0f}%)')
print('top respostas curtas:', short.most_common(15))
import random; random.seed(1)
print('--- amostra do que o Claude perguntou antes de um OK:')
for a in random.sample(asks, min(8,len(asks))): print(' •', a)
print('--- aprovações respondendo commit/push/deploy:', sum(1 for a in asks if re.search(r'commit|push|deploy|produção|merge|rebase', a, re.I)), 'de', len(asks), '(amostra até 400)')
print('--- aprovações respondendo escolha entre opções:', sum(1 for a in asks if re.search(r'qual (você|prefere|escolhe)|opç|1\.|2\.|\bou\b', a, re.I)))
# amostra de curtas não-aprovação
oth = collections.Counter()
for f in files:
    prev=None
    for line in open(f, errors='ignore'):
        try: e=json.loads(line)
        except: continue
        if e.get('type')=='assistant': prev=1
        elif e.get('type')=='user' and not e.get('isMeta') and prev:
            t=text_of(e.get('message',{}))
            if t and not t.startswith('<') and len(t.strip())<=60 and not APPROVAL.match(t.strip()): oth[t.strip().lower()[:40]]+=1
            prev=None
print('top curtas_outras:', oth.most_common(25))
