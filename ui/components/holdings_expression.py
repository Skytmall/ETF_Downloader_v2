import re
from decimal import Decimal
def predicate(expression,numeric):
    s=expression.strip()
    if not s:return lambda v:True
    tokens=[t.strip() for t in re.findall(r'[^&|()]+|[&|()]',s) if t.strip()]; pos=0
    def atom():
        nonlocal pos
        if pos>=len(tokens):raise ValueError('缺少條件')
        t=tokens[pos].strip();pos+=1
        if t=='(':
            f=expr()
            if pos>=len(tokens) or tokens[pos]!=')':raise ValueError('缺少右括號')
            pos+=1;return f
        if not t or t in '&|)':raise ValueError('缺少條件')
        m=re.fullmatch(r'(>=|<=|!=|==|>|<|=|!)?\s*([^<>=!].*)',t)
        if not m:raise ValueError('缺少有效比較值')
        op=m[1] or ''; val=m[2].strip()
        if val.lower() in ('null','空值'):
            if op not in ('','=', '==','!=','!'):raise ValueError('空值僅支援等於或不等於')
            return lambda v:(v is not None) if op in ('!=','!') else (v is None)
        if numeric:
            try:n=Decimal(val.replace(',','').removesuffix('%'))
            except Exception:raise ValueError('請輸入有效數字')
            if not n.is_finite():raise ValueError('請輸入有限數字')
            def f(v):
                if v is None:return False
                x=Decimal(str(v));return {'>':x>n,'<':x<n,'>=':x>=n,'<=':x<=n,'!=':x!=n,'!':x!=n,'=':x==n,'==':x==n,'':x==n}[op]
            return f
        if op in ('>','<','>=','<='):raise ValueError('文字欄位不支援大小比較')
        val=val.casefold()
        def f(v):
            if v is None:return False
            x=str(v).casefold();return x==val if op in ('=','==') else x!=val if op=='!=' else val not in x if op=='!' else val in x
        return f
    def conjunction():
        nonlocal pos
        f=atom()
        while pos<len(tokens) and tokens[pos]=='&':
            pos+=1;g=atom();f=lambda v,f=f,g=g:f(v) and g(v)
        return f
    def expr():
        nonlocal pos
        f=conjunction()
        while pos<len(tokens) and tokens[pos]=='|':
            pos+=1;g=conjunction();f=lambda v,f=f,g=g:f(v) or g(v)
        return f
    f=expr()
    if pos!=len(tokens):raise ValueError('多餘的運算符或括號')
    return f
