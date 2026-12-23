import os, sqlite3, json, time, secrets, re, urllib.request, urllib.error
BOT_TOKEN = os.getenv("BOT_TOKEN", "9261412722:AAEXS53h0Zq7E1XoLjlRU2VxjSIXJfGwP70")
ADMIN_IDS = {123456789}  
DB_PATH = "giveaways.db"
def init_db():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS giveaways (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            channel TEXT DEFAULT '',
            status TEXT DEFAULT 'active',
            winner_id INTEGER,
            winner_name TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS participants (
            giveaway_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            username TEXT DEFAULT '',
            full_name TEXT DEFAULT '',
            PRIMARY KEY (giveaway_id, user_id)
        )
    """)
    conn.commit()
    conn.close()

def setup():
    global db
    init_db()
    db=sqlite3.connect(DB_PATH)
    db.row_factory=sqlite3.Row
    cols={x[1] for x in db.execute('pragma table_info(giveaways)')}
    for k,t in [('owner','INTEGER DEFAULT 0'),('post','TEXT'),('mode',"TEXT DEFAULT 'jury'"),('label',"TEXT DEFAULT 'Участвовать'"),('icon','TEXT')]:
        if k not in cols:
            db.execute(f'ALTER TABLE giveaways ADD COLUMN {k} {t}')
    db.execute('CREATE TABLE IF NOT EXISTS deliveries(g INTEGER,u INTEGER,PRIMARY KEY(g,u))')
    db.commit()

class Error(Exception): pass

def api(method,**data):
    req=urllib.request.Request('https://api.telegram.org/bot'+BOT_TOKEN+'/'+method,json.dumps(data).encode(),{'Content-Type':'application/json'})
    try:
        with urllib.request.urlopen(req,timeout=45) as r:
            return json.load(r)['result']
    except urllib.error.HTTPError as e:
        info=json.load(e)
        if e.code==429: time.sleep(info.get('parameters',{}).get('retry_after',2))
        raise Error(info.get('description','Ошибка Telegram')) from None
    except (OSError,ValueError):
        raise Error('Нет соединения с Telegram') from None

def btn(t,d,style=None,icon=None):
    b={'text':t,'url' if d.startswith('https://') else 'callback_data':d}
    if style:b['style']=style
    if icon:b['icon_custom_emoji_id']=icon
    return b

home=btn('‹ Главное меню','home')
cancel=btn('Отменить','home')
states={}
def send(u,s,*rows,post=None):
    p=dict(chat_id=u,reply_markup={'inline_keyboard':[r if isinstance(r,list) else [r] for r in rows]})
    post=post or {}
    media=post.get('media')
    k='caption' if media else 'text'
    ek='caption_entities' if media else 'entities'
    p[k]=s
    if media:p[media]=post['file']
    if post.get('entities'):p[ek]=post['entities']
    method='send'+media.title() if media else 'sendMessage'
    try:return api(method,**p)
    except Error as e:
        if '400' not in str(e) and 'Bad Request' not in str(e):raise
        p[ek]=[x for x in p.get(ek,[]) if x['type']!='custom_emoji']
        for row in p['reply_markup']['inline_keyboard']:
            for b in row:b.pop('icon_custom_emoji_id',None)
        return api(method,**p)

def one(sql,*args):return db.execute(sql,args).fetchone()
def link(i):return f'https://t.me/{name}?start=ga_{i}'
def menu(u):
    states.pop(u,None)
    rows=[btn('Создать розыгрыш','new','success'),btn('Мои участия','tickets'),btn('Мои конкурсы','mine'),btn('Как участвовать','help','primary')]
    if u in ADMIN_IDS:rows.append(btn('Управление конкурсами','admin'))
    send(u,'🏆 РОЗЫГРЫШИ И ПОДАРКИ\n\nОткрой ссылку организатора и получи свой билет. Здесь можно проверить результат или создать свой конкурс.',*rows)

def card(u,g,preview=False):
    i=g.get('id',0)
    post=json.loads(g.get('post') or '{}')
    s=post.get('text') or g['title']
    rows=[]
    if g['channel']:rows.append(btn('Подписаться  ↗','https://t.me/'+g['channel'].lstrip('@')))
    s+='\n\n━━━━━━━━━━━━\n🏅 '+('Случайный выбор' if g['mode']=='random' else 'Победителя выбирает администрация')
    if g['channel']:s+='\n📢 Подписка на '+g['channel']
    if preview or g['status']=='active':
        rows.append(btn(g['label'],f'join:{i}' if i else 'demo','success',g.get('icon')))
    else:s+='\n🏆 Итоги · '+(g['winner_name'] or str(g['winner_id']))
    if preview:rows.extend([btn('Опубликовать','publish','primary'),btn('Изменить пост','rewrite'),btn('Настроить кнопку','button'),btn('Изменить условия','conditions'),cancel])
    else:
        ticket=one('select rowid from participants where giveaway_id=? and user_id=?',i,u)
        if ticket:s+=f"\n🎟 Твой билет №{ticket[0]}"
        rows.append(home)
    send(u,s,*rows,post=post)

def wizard(u,d,m):
    st=states[u]
    step=st['step']
    t=m.get('text','').strip()
    if d=='rewrite':step='post';m={};t=''
    if d=='conditions':step='channel';t=''
    if d=='button':step='button';t=''
    st['step']=step
    if step=='post':
        raw=m.get('text') or m.get('caption','')
        media=next((k for k in ('photo','animation','video') if k in m),None)
        if not raw.strip() or len(raw.encode('utf-16-le'))//2>(800 if media else 3800):
            return send(u,'🎨 Пришли оформленный пост. Первая строка станет названием.\n\nДобавь приз, сроки и условия. Можно использовать жирный текст, ссылки и Premium-эмодзи. До 3800 символов или до 800 с фото, GIF или видео.',cancel)
        post=dict(text=raw,entities=m.get('entities') or m.get('caption_entities',[]),media=media)
        if media:post['file']=(m[media][-1] if media=='photo' else m[media])['file_id']
        st.update(title=raw.strip().splitlines()[0][:70],post=json.dumps(post))
        if 'mode' in st:step='preview'
        else:step='channel';t=''
    if step=='channel':
        st['step']='channel'
        if d=='skip':t=''
        elif not re.fullmatch('@[A-Za-z0-9_]{4,32}',t):
            return send(u,'📢 Укажи публичный канал в формате @channel. Для проверки подписки добавь бота в администраторы канала.',btn('Без подписки','skip'),cancel)
        if t:
            try:ok=api('getChatMember',chat_id=t,user_id=bot_id)['status'] in ('administrator','creator')
            except Error:ok=False
            if not ok:return send(u,'Не удалось подтвердить права бота. Проверь канал и повтори ввод.',btn('Без подписки','skip'),cancel)
        st.update(channel=t,step='mode')
        return send(u,'🏅 Как определить победителя? Способ будет виден до участия. Итоги запускаются вручную. В режиме жюри выбирает только администратор бота.',btn('Случайно','random'),btn('Жюри','jury'),cancel)
    if step=='mode':
        if d not in ('random','jury'):return send(u,'Выбери способ выше.',cancel)
        st['mode']=d
    if step=='button':
        if not t or len(t)>40 or '\n' in t:return send(u,'Введи текст кнопки до 40 символов. Можно поставить Premium-эмодзи в начале.',cancel)
        st['icon']=None
        for e in m.get('entities',[]):
            if e['type']=='custom_emoji' and not e['offset']:
                st['icon']=e['custom_emoji_id']
                t=m['text'].encode('utf-16-le')[2*e['length']:].decode('utf-16-le').strip()
                break
        st['label']=t or 'Участвовать'
    if d=='publish' and step=='preview':
        with db:
            i=db.execute('insert into giveaways(owner,title,channel,post,mode,label,icon) values(?,?,?,?,?,?,?)',(u,*(st.get(k) for k in ('title','channel','post','mode','label','icon')))).lastrowid
        del states[u]
        send(u,'✅ Конкурс создан. Поделись ссылкой или перешли карточку ниже.\n'+link(i),btn('Управлять',f'manage:{i}'),home)
        return card(u,dict(one('select * from giveaways where id=?',i)))
    st['step']='preview'
    card(u,st,True)

def dispatch(user,d,m):
    u=user['id']
    a,*parts=d.split(':')
    i,j,page=(list(map(int,parts))+[0,0,0])[:3]
    admin=u in ADMIN_IDS
    if a=='home':return menu(u)
    if a=='help':return send(u,'🎁 Как участвовать\n\n1. Открой ссылку организатора.\n2. Выполни условия и нажми кнопку участия.\n3. Проверь билет и итоги в «Мои участия».\n\nОдин аккаунт получает один билет.',home)
    if a=='new':
        states[u]=dict(step='post',label='Участвовать')
        return wizard(u,'',{})
    if a=='demo':return send(u,'Это предпросмотр. Сначала опубликуй конкурс.')
    if a in ('','rewrite','button','conditions','skip','random','jury','publish'):
        return wizard(u,d,m) if u in states else menu(u)
    if a in ('admin','mine','tickets'):
        if a=='admin' and not admin:return menu(u)
        where={'admin':'1','mine':'owner=?','tickets':'id in (select giveaway_id from participants where user_id=?)'}[a]
        data=db.execute('select * from giveaways where '+where+' order by id desc limit 9 offset ?',(() if a=='admin' else (u,))+(i*8,)).fetchall()
        dest='view' if a=='tickets' else 'manage'
        rows=[btn(('🟢 ' if x['status']=='active' else '🏁 ')+x['title'][:45],f"{dest}:{x['id']}") for x in data[:8]]
        if i:rows.append(btn('‹ Назад',f'{a}:{i-1}'))
        if len(data)>8:rows.append(btn('Дальше ›',f'{a}:{i+1}'))
        return send(u,{'admin':'Управление конкурсами','mine':'Мои конкурсы','tickets':'Мои участия'}[a]+('' if data else '\nПока пусто.'),*rows,home)
    g=one('select * from giveaways where id=?',i)
    if not g:return send(u,'Конкурс не найден.',home)
    g=dict(g)
    active=g['status']=='active'
    if a=='view' or (a=='join' and not active):return card(u,g)
    if a=='join':
        if g['channel']:
            try:
                member=api('getChatMember',chat_id=g['channel'],user_id=u)
            except Error:return send(u,'Не удалось проверить подписку. Сообщи организатору.',home)
            if member['status'] not in ('member','administrator','creator') and not member.get('is_member'):
                return send(u,'Сначала подпишись на канал.',btn('Подписаться','https://t.me/'+g['channel'].lstrip('@')),btn('Проверить',d))
        with db:
            added=db.execute('insert or ignore into participants values(?,?,?,?)',(i,u,user.get('username',''),user['first_name']+' '+user.get('last_name',''))).rowcount
        n=one('select rowid from participants where giveaway_id=? and user_id=?',i,u)[0]
        return send(u,('✅ Заявка принята' if added else 'Ты уже участвуешь')+f'\n🎟 Билет №{n}',btn('Мои участия','tickets'),home)
    if not admin and g['owner']!=u:return menu(u)
    count=one('select count(*) from participants where giveaway_id=?',i)[0]
    rand=g['mode']=='random'
    if a=='manage':
        rows=[btn('Посмотреть карточку',f'view:{i}')]
        if active and count:
            if rand:rows.append(btn('Подвести итоги',f'ask:{i}:0'))
            elif admin:rows.append(btn('Выбрать победителя',f'people:{i}:0'))
        s=g['title']+f'\n👥 Участников · {count}\n'+link(i)
        if active:s+='\n'+('Случайный выбор' if rand else 'Итоги подводит администратор бота')
        else:s+='\n🏆 '+str(g['winner_name'])
        return send(u,s,*rows,home)
    if not active or not count or (not rand and not admin):return card(u,g)
    back=btn('‹ К конкурсу',f'manage:{i}')
    if a=='people' and not rand:
        people=db.execute('select rowid,* from participants where giveaway_id=? order by rowid limit 10 offset ?',(i,j*10))
        rows=[btn(f"№{x['rowid']} · {x['full_name'][:26]} @{x['username']}",f"ask:{i}:{x['user_id']}") for x in people]
        if j:rows.append(btn('‹ Назад',f'people:{i}:{j-1}'))
        if count>(j+1)*10:rows.append(btn('Далее ›',f'people:{i}:{j+1}'))
        return send(u,'Выбери участника',*rows,back)
    if rand!=(j==0):return menu(u)
    q='select rowid,* from participants where giveaway_id=? order by rowid limit 1 offset ?'
    x=None if rand else one('select rowid,* from participants where giveaway_id=? and user_id=?',i,j)
    if not rand and not x:return menu(u)
    if a=='ask':return send(u,'Завершить конкурс?\n'+('Случайный выбор' if rand else f"{x['full_name']} · ID {j}"),btn('Подтвердить',f'finish:{i}:{j}','success'),back)
    if a!='finish':return menu(u)
    with db:
        if rand:x=one(q,i,secrets.randbelow(count))
        label=f"№{x['rowid']} · "+('@'+x['username'] if x['username'] else x['full_name'][:50])
        if db.execute("update giveaways set status='finished',winner_id=?,winner_name=? where id=? and status='active'",(x['user_id'],label,i)).rowcount:
            db.execute('insert or ignore into deliveries select giveaway_id,user_id from participants where giveaway_id=?',(i,))
            if g['owner']:db.execute('insert or ignore into deliveries values(?,?)',(i,g['owner']))
    send(u,'🏆 Победитель · '+label,home)

def run():
    global name,bot_id
    setup()
    me=api('getMe')
    name,bot_id=me['username'],me['id']
    offset=0
    while True:
        pending=db.execute('select * from deliveries join giveaways on id=g limit 5').fetchall()
        for r in pending:
            try:send(r['u'],'🏁 '+r['title']+'\n🏆 Победитель · '+r['winner_name'],btn('Итоги',f"view:{r['g']}"))
            except Error as e:
                if 'Forbidden' not in str(e) and 'Bad Request' not in str(e):continue
            with db:db.execute('delete from deliveries where g=? and u=?',(r['g'],r['u']))
            time.sleep(.06)
        try:updates=api('getUpdates',offset=offset,timeout=0 if pending else 25,allowed_updates=['message','callback_query'])
        except Error as e:
            print(str(e),flush=True)
            time.sleep(4)
            continue
        for update in updates:
            offset=update['update_id']+1
            c=update.get('callback_query')
            m=(c or update).get('message',{})
            if m.get('chat',{}).get('type')!='private':continue
            user=(c or m)['from']
            try:
                if c:
                    try:api('answerCallbackQuery',callback_query_id=c['id'])
                    except Error:pass
                    dispatch(user,c['data'],{})
                else:
                    t=m.get('text','')
                    match=re.fullmatch(r'/start ga_(\d{1,15})',t)
                    d='view:'+match[1] if match else 'admin' if t=='/admin' else 'home' if t.startswith('/') else ''
                    dispatch(user,d,m)
            except Exception as e:
                print(type(e).__name__,flush=True)
                try:send(user,'Не удалось выполнить действие. Проверь данные и открой меню.',home)
                except Error:pass

if __name__=='__main__':run()
