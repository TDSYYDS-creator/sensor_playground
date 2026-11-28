"""Restricted Python-subset interpreter. No eval, exec, imports, attributes or loops.

This worker receives JSON only. User code is traversed as data, never compiled/executed.
The only callable operations are numeric min/max/abs/round. The process is also timed out.
"""
import ast
import json
import math
import operator
import sys

ALLOWED = (ast.Module,ast.FunctionDef,ast.arguments,ast.arg,ast.Return,ast.Assign,ast.If,ast.Expr,
           ast.Name,ast.Load,ast.Store,ast.Constant,ast.Dict,ast.List,ast.Tuple,ast.Subscript,
           ast.BinOp,ast.UnaryOp,ast.BoolOp,ast.Compare,ast.IfExp,ast.Call,
           ast.Add,ast.Sub,ast.Mult,ast.Div,ast.USub,ast.UAdd,ast.Not,ast.And,ast.Or,
           ast.Lt,ast.LtE,ast.Gt,ast.GtE,ast.Eq,ast.NotEq)

def validate(source):
    if not isinstance(source,str) or len(source)>16000:
        raise ValueError("Policy source exceeds 16000 characters")
    tree = ast.parse(source)
    nodes = list(ast.walk(tree))
    if len(nodes)>600 or any(not isinstance(n,ALLOWED) for n in nodes):
        raise ValueError("Unsupported Python: use assignments, if, return, numeric operations and JSON subscripts only")
    if len(tree.body)!=1 or not isinstance(tree.body[0],ast.FunctionDef):
        raise ValueError("Expected exactly def decide(context):")
    f = tree.body[0]
    if f.name!="decide" or f.decorator_list or f.returns or getattr(f, "type_params", []) or len(f.args.args)!=1 or f.args.args[0].arg!="context" or f.args.args[0].annotation or f.args.defaults or f.args.vararg or f.args.kwarg or f.args.kwonlyargs or f.args.posonlyargs:
        raise ValueError("Interface must be def decide(context):")
    for n in nodes:
        if isinstance(n,ast.Name) and n.id.startswith("_"):
            raise ValueError("Private names forbidden")
        if isinstance(n,ast.Assign) and (len(n.targets)!=1 or not isinstance(n.targets[0],ast.Name) or n.targets[0].id in ("min","max","abs","round")):
            raise ValueError("Only local name assignment allowed")
        if isinstance(n,ast.Call) and (not isinstance(n.func,ast.Name) or n.func.id not in ("min","max","abs","round") or n.keywords):
            raise ValueError("Only numeric min/max/abs/round calls allowed")
    return f

class ReturnValue(Exception):
    def __init__(self,value):
        self.value=value

class Interpreter:
    def __init__(self,context):
        self.names={"context":context}
        self.budget=2000

    def bounded(self,value):
        if isinstance(value,(float,int)) and (not math.isfinite(value) or abs(value)>1e12):
            raise ValueError("Numeric limit exceeded")
        if isinstance(value,(str,list,dict,tuple)) and len(value)>1024:
            raise ValueError("Container limit exceeded")
        return value

    def expr(self,n):
        self.budget-=1
        if self.budget<0:
            raise ValueError("Instruction budget exceeded")
        if isinstance(n,ast.Constant): v=n.value
        elif isinstance(n,ast.Name): v=self.names[n.id]
        elif isinstance(n,ast.Dict): v={self.expr(k):self.expr(x) for k,x in zip(n.keys,n.values)}
        elif isinstance(n,(ast.List,ast.Tuple)): v=[self.expr(x) for x in n.elts]
        elif isinstance(n,ast.Subscript): v=self.expr(n.value)[self.expr(n.slice)]
        elif isinstance(n,ast.IfExp): v=self.expr(n.body if self.expr(n.test) else n.orelse)
        elif isinstance(n,ast.BinOp):
            a,b=self.expr(n.left),self.expr(n.right)
            if type(a) not in (int,float) or type(b) not in (int,float):
                raise ValueError("Arithmetic requires numbers")
            v={ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,ast.Div:operator.truediv}[type(n.op)](a,b)
        elif isinstance(n,ast.UnaryOp):
            a=self.expr(n.operand)
            v=not a if isinstance(n.op,ast.Not) else (1 if isinstance(n.op,ast.UAdd) else -1)*a
        elif isinstance(n,ast.BoolOp):
            v=self.expr(n.values[0])
            for x in n.values[1:]:
                if (isinstance(n.op,ast.And) and not v) or (isinstance(n.op,ast.Or) and v): break
                v=self.expr(x)
        elif isinstance(n,ast.Compare):
            left=self.expr(n.left)
            v=True
            ops={ast.Lt:operator.lt,ast.LtE:operator.le,ast.Gt:operator.gt,ast.GtE:operator.ge,ast.Eq:operator.eq,ast.NotEq:operator.ne}
            for op,right in zip(n.ops,n.comparators):
                b=self.expr(right)
                if not ops[type(op)](left,b): v=False; break
                left=b
        elif isinstance(n,ast.Call):
            args=[self.expr(x) for x in n.args]
            if not args or any(type(x) not in (int,float) for x in args):
                raise ValueError("Numeric calls require numeric arguments")
            v={"min":min,"max":max,"abs":abs,"round":round}[n.func.id](*args)
        else: raise ValueError("Unsupported expression")
        return self.bounded(v)

    def statements(self,body):
        for n in body:
            if isinstance(n,ast.Return): raise ReturnValue(self.expr(n.value))
            if isinstance(n,ast.Assign): self.names[n.targets[0].id]=self.expr(n.value)
            elif isinstance(n,ast.If): self.statements(n.body if self.expr(n.test) else n.orelse)
            elif isinstance(n,ast.Expr): self.expr(n.value)

def execute(source,context):
    f=validate(source)
    try: Interpreter(context).statements(f.body)
    except ReturnValue as r: return r.value
    raise ValueError("Policy did not return an action")

if __name__=="__main__":
    try:
        data=json.loads(sys.stdin.read(131073))
        result=execute(data["source"],data["context"])
        print(json.dumps({"result":result},allow_nan=False))
    except Exception as exc:
        print(json.dumps({"error":str(exc)}))
        sys.exit(1)
