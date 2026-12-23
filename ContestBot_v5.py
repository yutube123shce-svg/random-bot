import os, sqlite3, json, time, secrets, re, urllib.request, urllib.error
BOT_TOKEN = os.getenv("BOT_TOKEN", "9261412722:AAEXS53h0Zq7E1XoLjlRU2VxjSIXJfGwP70")
ADMIN_IDS = {123456789}  
ADMIN_IDS.add(1681939493)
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
    for k,t in [('owner','INTEGER DEFAULT 0'),('post','TEXT'),('mode',"TEXT DEFAULT 'jury'"),('label',"TEXT DEFAULT 'Участвовать'"),('icon','TEXT'),('cid','INTEGER'),('mid','INTEGER'),('required','TEXT')]:
        if k not in cols:
            db.execute(f'ALTER TABLE giveaways ADD COLUMN {k} {t}')
    db.execute('CREATE TABLE IF NOT EXISTS deliveries(g INTEGER,u INTEGER,PRIMARY KEY(g,u))')
    db.execute('create table if not exists copies(g integer,cid integer,mid integer,primary key(g,cid),unique(cid,mid))')
    db.execute('insert or ignore into copies select id,cid,mid from giveaways where mid is not null and cid is not null')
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
    fallback={id(b):b.pop('_fallback','🎁') for row in p['reply_markup']['inline_keyboard'] for b in row}
    p[k]=s
    if media:p[media]=post['file']
    if post.get('entities'):p[ek]=post['entities']
    method='send'+media.title() if media else 'sendMessage'
    try:return api(method,**p)
    except Error as e:
        if '400' not in str(e) and 'Bad Request' not in str(e):raise
        if not any(b.get('icon_custom_emoji_id') for row in p['reply_markup']['inline_keyboard'] for b in row):raise
        for row in p['reply_markup']['inline_keyboard']:
            for b in row:
                if b.pop('icon_custom_emoji_id',None):b['text']=fallback[id(b)]+' '+b['text']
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
    if preview or g['status']=='active':
        rows.append(btn(g['label'],f'join:{i}' if i else 'demo','success',g.get('icon')))
    else:s+='\n🏆 Итоги · '+(g['winner_name'] or str(g['winner_id']))
    if preview:rows.extend([btn('Опубликовать','publish','primary'),btn('Изменить пост','rewrite'),btn('Настроить кнопку','button'),btn('Изменить условия','conditions'),cancel])
    else:
        ticket=one('select rowid from participants where giveaway_id=? and user_id=?',i,u)
        if ticket:s+=f"\n🎟 Твой билет №{ticket[0]}"
        rows.append(home)
    send(u,s,*rows,post=post)

def required(g):
    if g.get('required'):return json.loads(g['required'])
    return [[g.get('cid') or g['channel'],g['channel']]] if g['channel'] else []

def emojis(items):
    return sorted((e['offset'],e['length'],e['custom_emoji_id']) for e in items if e['type']=='custom_emoji')

def channel(text):
    match=re.fullmatch(r'(?:@|(?:https?://)?t\.me/)([a-z][a-z0-9_]{3,31})/?',text.strip(),re.I)
    return '@'+match[1] if match else None

def verify(ch,u):
    chat=api('getChat',chat_id=ch)
    if chat['type']!='channel':raise Error('Не канал')
    for uid in (bot_id,u):
        member=api('getChatMember',chat_id=chat['id'],user_id=uid)
        if member['status']!='creator' and not (member['status']=='administrator' and member.get('can_post_messages')):
            raise Error('Нет прав')
    return chat['id']

def wizard(u,d,m):
    st=states[u]
    step=st['step']
    t=m.get('text','').strip()
    if step=='attach':return attach(u,st['gid'],m)
    if step=='channel':
        names=[channel(x) for x in re.split(r'[\s,;]+',t.strip(' ,;'))]
        if not t or not all(names):
            return send(u,'📢 Пришли ссылки или имена каналов списком через пробел, запятую или с новой строки. Конкурс выйдет во всех каналах. У тебя и бота должно быть право публикации в каждом.',cancel)
        targets={}
        for alias in dict.fromkeys(names):
            try:targets[verify(alias,u)]=alias
            except Error:return send(u,'Проверь права публикации у себя и бота в '+alias+'. Пришли весь список заново.',cancel)
        cid=next(iter(targets))
        st.update(channel=targets[cid],cid=cid,required=list(targets.items()),step='label')
        return send(u,'Публикация и обязательная подписка · '+', '.join(targets.values())+'\n\nВыбери текст кнопки',btn('Участвовать','short'),btn('Принять участие','long'),cancel)
    if step=='label':
        if d not in ('short','long'):return send(u,'Выбери текст кнопки выше.',cancel)
        st.update(label='Участвовать' if d=='short' else 'Принять участие',step='icon')
        return send(u,'Выбери значок или отправь один Premium-эмодзи. У обычного стикера возьму его эмодзи.',[btn(x,'pic:'+str(n)) for n,x in enumerate('🎁🏆⭐🔥🎉')],btn('Без значка','plain'),cancel)
    if step=='icon':
        sticker=m.get('sticker',{})
        icon=sticker.get('custom_emoji_id') or next((e['custom_emoji_id'] for e in m.get('entities',[]) if e['type']=='custom_emoji'),None)
        emoji=sticker.get('emoji','')
        if d.startswith('pic:'):emoji='🎁🏆⭐🔥🎉'[int(d.split(':')[1])]
        elif d=='plain':emoji='';icon=None
        elif not icon and not emoji:return send(u,'Отправь Premium-эмодзи или выбери значок выше.',btn('Без значка','plain'),cancel)
        st.update(step='post',icon=icon,fallback=emoji or t[:5] or '🎁')
        if emoji and not icon:st['label']=emoji+' '+st['label']
        return send(u,'📣 Следующее сообщение выйдет во всех каналах: '+', '.join(x[1] for x in st['required'])+'.\n\nПришли текст до 3800 символов или фото, видео, GIF с подписью до 800 символов. Первая строка станет названием. Укажи приз, условия и сроки. Альбомы не поддерживаются.',btn(st['label'],'demo','success',icon),btn('Привязать оригиналы без автопубликации','native'),cancel)
    if d=='native':
        st['native']=True
        return send(u,'Перешли исходный пост из канала. Автопубликация отключена. Бот добавит кнопку к оригиналу, сохранив оформление.',cancel)
    if d:return send(u,'Жду пост для публикации.',cancel)
    raw=m.get('text') or m.get('caption','')
    media=next((k for k in ('photo','animation','video') if k in m),None)
    if m.get('media_group_id') or not raw.strip() or (not media and not t) or len(raw.encode('utf-16-le'))//2>(800 if media else 3800):
        return send(u,'Отправь один пост с текстом до 3800 символов или подписью до 800.',cancel)
    post=dict(text=raw,entities=m.get('entities') or m.get('caption_entities',[]),media=media)
    if media:post['file']=(m[media][-1] if media=='photo' else m[media])['file_id']
    try:
        if any(verify(alias,u)!=cid for cid,alias in st['required']):raise Error('Канал изменён')
    except Error:return send(u,'Права или адрес канала изменились. Проверь настройки и начни заново.',home)
    with db:
        i=db.execute("""insert into giveaways(owner,title,channel,post,mode,label,icon,cid,status)
            values(?,?,?,?,'jury',?,?,?,'pending')""",(u,raw.strip().splitlines()[0][:70],st['channel'],json.dumps(post),st['label'],st['icon'],st['cid'])).lastrowid
        db.execute('update giveaways set required=? where id=?',(json.dumps(st['required']),i))
    states.pop(u,None)
    g=dict(one('select * from giveaways where id=?',i))
    if st.get('native'):
        with db:db.execute("update giveaways set status='draft' where id=?",(i,))
        states[u]=dict(step='attach',gid=i)
        return attach(u,i,m)
    publish(u,g)

def missing_posts(g):
    return [(cid,ch) for cid,ch in required(g) if not one('select 1 from copies where g=? and cid=?',g['id'],cid)]

def record(g,cid,mid):
    with db:
        db.execute('insert into copies values(?,?,?)',(g['id'],cid,mid))
        db.execute("update giveaways set status='active' where id=?",(g['id'],))

def publish(u,g):
    post=json.loads(g['post'])
    i=g['id']
    notes=[]
    for cid,ch in missing_posts(g):
        try:
            if verify(ch,u)!=cid:raise Error('Изменился адрес канала')
            button=btn(g['label'],link(i),'success',g['icon'])
            sent=send(cid,post['text'],button,post=post)
        except Error as e:
            notes.append(ch+' · нет подтверждения. Проверь канал. '+str(e)[:90])
            continue
        if emojis(post['entities'])!=emojis(sent.get('entities') or sent.get('caption_entities') or []):
            try:
                api('deleteMessage',chat_id=cid,message_id=sent['message_id'])
                notes.append(ch+' · Telegram заменил эмодзи. Копия удалена.')
            except Error:notes.append(ch+' · удали пост с заменёнными эмодзи вручную.')
            continue
        record(g,cid,sent['message_id'])
        notes.append('✅ '+ch)
        if g['icon'] and not any(b.get('icon_custom_emoji_id')==g['icon'] for row in sent.get('reply_markup',{}).get('inline_keyboard',[]) for b in row):
            notes.append('Telegram не подтвердил Premium-значок кнопки.')
    if missing_posts(g):
        with db:db.execute("update giveaways set status='draft' where id=? and status='pending'",(i,))
        notes.append('Для сохранения оформления нажми «Привязать оригинал».')
    send(u,'\n'.join(notes)+'\n'+link(i),*actions(g),home)

def actions(g):
    i=g['id']
    return ([btn('Привязать оригинал',f'attach:{i}'),btn('Повторить для недостающих каналов',f'retry:{i}')] if missing_posts(g) else [])+[btn('Настройки конкурса',f'manage:{i}')]

def attach(u,i,m):
    g=dict(one('select * from giveaways where id=?',i))
    if g['owner']!=u or g['status'] not in ('active','draft'):return menu(u)
    origin=m.get('forward_origin',{})
    cid=origin.get('chat',{}).get('id')
    ch=dict(missing_posts(g)).get(cid)
    if not ch or origin.get('type')!='channel':
        return send(u,'Опубликуй исходный пост самостоятельно в каждом из этих каналов и перешли сюда по одному сообщению из каждого. Боту нужно право редактирования сообщений.\n'+', '.join(x[1] for x in missing_posts(g)),cancel)
    post=json.loads(g['post'])
    if (m.get('text') or m.get('caption'))!=post['text'] or emojis(m.get('entities') or m.get('caption_entities') or [])!=emojis(post['entities']):
        return send(u,'Текст или Premium-эмодзи отличаются от оригинала. Перешли нужный пост.',cancel)
    mid=origin['message_id']
    if one('select 1 from copies where cid=? and mid=?',cid,mid):return send(u,'Пост уже привязан.',cancel)
    try:
        if verify(ch,u)!=cid:raise Error('Изменился канал')
        api('editMessageReplyMarkup',chat_id=cid,message_id=mid,reply_markup={'inline_keyboard':[[btn(g['label'],link(i),'success')]]})
    except Error:return send(u,'Не удалось добавить кнопку. Проверь право бота редактировать сообщения в канале.',cancel)
    record(g,cid,mid)
    if missing_posts(g):return send(u,'✅ '+ch+'\nОстались '+', '.join(x[1] for x in missing_posts(g)),cancel)
    states.pop(u,None)
    send(u,'✅ Все посты привязаны.',btn('Настройки конкурса',f'manage:{i}'),home)

def results(g,label):
    copies=db.execute('select cid,mid from copies where g=?',(g['id'],)).fetchall()
    if not copies:return result_one(g,label)
    return ''.join(result_one(dict(g,cid=c,mid=m),label) for c,m in copies)

def result_one(g,label):
    if not g['cid']:return ''
    try:
        api('sendMessage',chat_id=g['cid'],text='🏆 Итоги конкурса «'+g['title']+'»\nПобедитель · '+label,reply_parameters={'message_id':g['mid'],'allow_sending_without_reply':True} if g['mid'] else None)
    except Error:return '\nНе удалось отправить итоги в канал. Проверь права и опубликуй итоги вручную.'
    if g['mid']:
        try:api('editMessageReplyMarkup',chat_id=g['cid'],message_id=g['mid'],reply_markup={'inline_keyboard':[[btn('🏁 Итоги',link(g['id']))]]})
        except Error:return '\nКнопка в посте осталась прежней. Приём заявок закрыт.'
    return ''

def dispatch(user,d,m):
    u=user['id']
    a,*parts=d.split(':')
    i,j,page=(list(map(int,parts))+[0,0,0])[:3]
    admin=u in ADMIN_IDS
    if a=='home':return menu(u)
    if a=='help':return send(u,'🎁 Как участвовать\n\n1. Открой ссылку организатора.\n2. Выполни условия и нажми кнопку участия.\n3. Проверь билет и итоги в «Мои участия».\n\nОдин аккаунт получает один билет.',home)
    if a=='new':
        states[u]=dict(step='channel')
        return wizard(u,'',{})
    if a=='demo':return send(u,'Это образец кнопки. Пришли пост для публикации.')
    if a in ('','short','long','pic','plain','native'):
        return wizard(u,d,m) if u in states else menu(u)
    states.pop(u,None)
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
    if a in ('attach','retry') and g['owner']==u and g['status'] in ('draft','active') and g['post'] and missing_posts(g):
        if a=='retry':return publish(u,g)
        states[u]=dict(step='attach',gid=i)
        return attach(u,i,{})
    if g['status']=='draft':
        if u==g['owner']:return send(u,'Ожидает публикации · '+g['title'],*actions(g)[:-1],home)
        return send(u,'Конкурс ещё не опубликован.',home)
    if g['status']=='pending':
        if u!=g['owner'] and not admin:return send(u,'Ожидается подтверждение публикации.',home)
        if a!='recover':return send(u,'Проверь канал. Активируй конкурс только если пост появился.',btn('Пост опубликован',f'recover:{i}'),home)
        with db:db.execute("update giveaways set status='active' where id=?",(i,))
        return send(u,'Конкурс активирован.',home)
    if a=='view' or (a=='join' and not active):return card(u,g)
    if a=='join':
        missing=[]
        errors=[]
        for cid,alias in required(g):
            try:member=api('getChatMember',chat_id=cid,user_id=u)
            except Error:
                errors.append(alias)
                continue
            if member['status'] not in ('member','administrator','creator') and not member.get('is_member'):
                missing.append(btn(alias,'https://t.me/'+alias.lstrip('@')))
        if missing or errors:
            msg='Подпишись на оставшиеся каналы.' if missing else ''
            if errors:msg+='\nНе удалось проверить '+', '.join(errors)+'. Сообщи организатору.'
            return send(u,msg.strip(),*missing,btn('Проверить подписки',d,'success'),home)
        with db:
            added=db.execute('insert or ignore into participants values(?,?,?,?)',(i,u,user.get('username',''),user['first_name']+' '+user.get('last_name',''))).rowcount
        n=one('select rowid from participants where giveaway_id=? and user_id=?',i,u)[0]
        return send(u,('✅ Заявка принята' if added else 'Ты уже участвуешь')+f'\n🎟 Билет №{n}',btn('Мои участия','tickets'),home)
    if not admin and g['owner']!=u:return menu(u)
    count=one('select count(*) from participants where giveaway_id=?',i)[0]
    rand=g['mode']=='random'
    if a=='manage':
        rows=[btn('Посмотреть карточку',f'view:{i}')]
        if active and u==g['owner'] and g['post'] and one('select 1 from copies where g=?',i):rows.extend(actions(g)[:-1])
        if active and count and admin:
            if rand:rows.append(btn('Подвести итоги',f'ask:{i}:0'))
            elif admin:rows.append(btn('Завершить и выбрать победителя',f'people:{i}:0'))
        s=g['title']+f'\n👥 Участников · {count}\n'+link(i)
        if active and not count:s+='\nПока нет участников.'
        if active:s+='\n'+('Случайный выбор' if rand else 'Итоги подводит администратор бота')
        else:s+='\n🏆 '+str(g['winner_name'])
        return send(u,s,*rows,home)
    if not active or not count or not admin:return card(u,g)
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
    if a=='ask':return send(u,'Завершить конкурс?\n'+('Случайный выбор' if rand else f"{x['full_name']} · ID {j}"),btn('Завершить и объявить итоги',f'finish:{i}:{j}','success'),back)
    if a!='finish':return menu(u)
    with db:
        if rand:x=one(q,i,secrets.randbelow(count))
        label=f"№{x['rowid']} · "+('@'+x['username'] if x['username'] else x['full_name'][:50])
        if db.execute("update giveaways set status='finished',winner_id=?,winner_name=? where id=? and status='active'",(x['user_id'],label,i)).rowcount:
            db.execute('insert or ignore into deliveries select giveaway_id,user_id from participants where giveaway_id=?',(i,))
            if g['owner']:db.execute('insert or ignore into deliveries values(?,?)',(i,g['owner']))
    send(u,'🏆 Победитель · '+label+results(g,label),home)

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
