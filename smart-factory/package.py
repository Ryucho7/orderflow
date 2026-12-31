"""공장과 연동하는 산업단지 고정 소스만 결정적 ZIP으로 묶는다."""
import os,pathlib,zipfile
base=pathlib.Path(__file__).resolve().parent
root=pathlib.Path(os.getenv("PLANT_PROJECTS",str(base)))
old=base.parent/"industry"
out=pathlib.Path(os.getenv("DC_OUT",str(base/"build")))
out.mkdir(parents=True,exist_ok=True)
with zipfile.ZipFile(out/"plant.zip","w") as z:
    def put(name,path):
        z.writestr(zipfile.ZipInfo(name),path.read_text(encoding="utf8"))
    put("runner.py",base/"runner.py")
    put("supply.py",old/"runner.py")
    for folder,names in [(old,["Warehouse","Purchase","Forecast","Route","Trace"]),
                         (root,["Factory","Sensor","Maintenance","Quality","Energy"])]:
        for name in names:
            path=folder/(name+"Flow")/"src"
            put(name.lower()+".py",path/(name.lower()+".py"))
            for key,asset,file in [("Maintenance","service_data","forest.json"),("Quality","vision_data","weights.json"),
                                   ("Forecast","forecast_data","model.json")]:
                if key==name:
                    for resource in ["__init__.py",file]:
                        put(asset+"/"+resource,path/asset/resource)
