"""다섯 고정 커밋의 원고와 실제 소스 구간을 검증하고 Pages용 파일을 만든다."""
import os, pathlib, json, subprocess, sys

root=pathlib.Path(os.getenv("DELIVERY_PROJECTS",str(pathlib.Path(__file__).resolve().parent)))
all_projects=[]
questions=set()
for key in ("Identity","Recommend","Fraud","Kitchen","Dispatch"):
    name=key+"Flow"
    folder=root/name
    data=json.loads((folder/"학습자료.json").read_text(encoding="utf8"))
    assert data["name"]==name and data["slug"]==key.lower()
    assert len(data["steps"])==len(data["sources"])==12
    for fields in data["steps"]:
        assert len(fields)==7 and all(len(x.strip())>=3 for x in fields)
        for q in fields[3],fields[5]:
            assert q.endswith("?") and q not in questions
            questions.add(q)
    revision=subprocess.check_output(["git","rev-parse","HEAD"],cwd=folder,text=True).strip()
    sources=[]
    for file,a,b in data["sources"]:
        assert file.startswith("src/") and ".." not in file and file.endswith((".py",".java"))
        lines=subprocess.check_output(["git","show",revision+":"+file],cwd=folder,encoding="utf8").splitlines()
        assert 1<=a<=b<=len(lines),(name,file,a,b)
        sources.append(dict(url=f"https://github.com/Ryucho7/{name.lower()}/blob/{revision}/{file}#L{a}-L{b}",
                            label=f"{pathlib.Path(file).name} {a}–{b}행",code="\n".join(lines[a-1:b])))
    data["sources"]=sources
    all_projects.append(data)
assert len(questions)==120
if len(sys.argv)==2:
    pathlib.Path(sys.argv[1]).write_text(json.dumps(all_projects,ensure_ascii=False,indent=2)+"\n",encoding="utf8",newline="\n")
print("60단계, 원문 60구간, 고유 문답 120쌍 확인")
