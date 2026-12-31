"""각 프로젝트의 동일 원문과 고정 결정 트리를 재현 가능한 ZIP으로 묶는다."""
import os,pathlib,zipfile
base=pathlib.Path(__file__).resolve().parent
root=pathlib.Path(os.getenv("FIN_PROJECTS",str(base)))
out=pathlib.Path(os.getenv("DC_OUT",str(base/"build")))
out.mkdir(parents=True,exist_ok=True)
with zipfile.ZipFile(out/"finance.zip","w") as z:
    def put(name,path):
        z.writestr(zipfile.ZipInfo(name),path.read_text(encoding="utf8"))
    put("runner.py",base/"runner.py")
    for n in ("Bank","Transfer","Wallet","Clearing","Risk"):
        file=n.lower()+".py"
        put(file,root/(n+"Flow")/"src"/file)
    for f in ("risk_data/__init__.py","risk_data/tree.json"):
        put(f,root/"RiskFlow/src"/f)
