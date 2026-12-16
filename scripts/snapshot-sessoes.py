import json,subprocess,glob,os,re
ags=json.loads(subprocess.run(['claude','agents','--json'],capture_output=True,text=True).stdout)
for a in ags:
    if a['name']=='jarbas': continue
    fs=glob.glob(os.path.expanduser(f"~/.claude/projects/*/{a['sessionId']}.jsonl"))
    last=''; 
    if fs:
        for line in open(fs[0],errors='ignore'):
            try: e=json.loads(line)
            except: continue
            if e.get('type')=='assistant' and not e.get('isSidechain'):
                t='\n'.join(b.get('text','') for b in e['message'].get('content',[]) if isinstance(b,dict) and b.get('type')=='text').strip()
                if t: last=t
            elif e.get('type')=='user' and not e.get('isMeta') and isinstance(e['message'].get('content'),str) and not e['message']['content'].startswith('<'): last=''
    qs=[s for s in re.split(r'(?<=[?])\s|\n',last) if '?' in s]
    q=qs[-1].strip()[:150] if qs else ''
    kind='ESPERA VOCÊ' if (a['status']=='idle' and q) else ('trabalhando' if a['status']!='idle' else 'parada sem pergunta')
    print(f"{a['name']:<18} {kind:<20} {q or last[-110:].replace(chr(10),' ')}")
