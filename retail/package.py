"""검증한 각 독립 프로젝트의 원본에서 필요한 모듈만 배포 ZIP에 포함한다."""
import os,pathlib,zipfile
base=pathlib.Path(__file__).resolve().parent
root=pathlib.Path(os.getenv("MART_PROJECTS",str(base)))
out=pathlib.Path(os.getenv("DC_OUT",str(base/"build")))
out.mkdir(parents=True,exist_ok=True)
with zipfile.ZipFile(out/"retail.zip","w") as z:
    def put(name,path):
        z.writestr(zipfile.ZipInfo(name),path.read_text(encoding="utf8"))
    for file in ("runner.py","market.py","benefit.py"):
        put(file,base/file)
    put("money.py",base.parent/"finance/runner.py")
    put("town.py",base.parent/"smart-city/runner.py")
    for group,names in [(root,("Product","Pricing","Checkout","Shelf","Fresh")),
                        ("finance",("Bank","Transfer","Wallet","Clearing","Risk")),
                        ("industry",("Warehouse","Purchase","Trace","Forecast")),
                        ("smart-city",("Parking","Transit","Access","Charge","Crowd")),
                        ("smart-factory",("Energy","Factory")),("delivery-lab",("Dispatch",))]:
        for n in names:
            folder=base.parent/group/(n+"Flow")/"src"
            name=n.lower()+".py"
            put(name,folder/name)
            if n in ("Risk","Forecast"):
                prefix=n.lower()+"_data/"
                for file in ("__init__.py","tree.json" if n=="Risk" else "model.json"):
                    put(prefix+file,folder/prefix/file)
