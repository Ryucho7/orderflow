"""고정된 다섯 저장소와 기존 수요·전력 계산만 패키징한다."""
import os,pathlib,zipfile
base=pathlib.Path(__file__).resolve().parent
root=pathlib.Path(os.getenv("SMART_PROJECTS",str(base)))
out=pathlib.Path(os.getenv("DC_OUT",str(base/"build")))
out.mkdir(parents=True,exist_ok=True)
with zipfile.ZipFile(out/"city.zip","w") as z:
    def put(name,path):
        z.writestr(zipfile.ZipInfo(name),path.read_text(encoding="utf8"))
    put("runner.py",base/"runner.py")
    for n in ("Parking","Charge","Transit","Access","Crowd"):
        file=n.lower()+".py"
        put(file,root/(n+"Flow")/"src"/file)
    forecast=base.parent/"industry/ForecastFlow/src"
    put("forecast.py",forecast/"forecast.py")
    put("energy.py",base.parent/"smart-factory/EnergyFlow/src/energy.py")
    for name in ("forecast_data/__init__.py","forecast_data/model.json"):
        put(name,forecast/name)
