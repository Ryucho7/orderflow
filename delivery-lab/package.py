"""고정 모듈의 공개 로직만 패키징한다. 외부 인프라 설정이나 로컬 키는 제외한다."""
import os, zipfile, pathlib
base=pathlib.Path(__file__).resolve().parent
root=pathlib.Path(os.getenv("DELIVERY_PROJECTS",str(base)))
target=pathlib.Path(os.getenv("DC_OUT",str(base/"build")))
target.mkdir(parents=True,exist_ok=True)
with zipfile.ZipFile(target/"delivery.zip","w") as out:
    files=[base/"runner.py"]
    for name in ("Identity","Recommend","Fraud","Kitchen","Dispatch"):
        files.append(root/(name+"Flow")/"src"/(name.lower()+".py"))
    for path in files:
        out.writestr(zipfile.ZipInfo(path.name),path.read_text(encoding="utf8"))
