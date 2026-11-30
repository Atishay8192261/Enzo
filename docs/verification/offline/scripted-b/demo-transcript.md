# Demo: add up a month's expenses

Brain: scripted-b. Task: reads the CSV, writes total.md with 412.75, remembers where it is.

**You:** Add up the amounts in expenses/november.csv, write the total to expenses/total.md, and remember that my November total is in that file. Tell me the total.

→ `load_tools` `{"toolboxes": ["files"]}`

← {"loaded":["files"],"tools":["list_files","read_file","create_file","edit_file","delete_file","run_command"]}

→ `read_file` `{"path": "expenses/november.csv"}`

← <untrusted-data source="read_file" id="ee2b2751b209fbe4"> {"path":"expenses/november.csv","location":"/tmp/enzo-eval-2mn64xrk/Enzo/expenses/november.csv","text":"date,item,amount\n2026-11-02,groceries,82.40\n2026-11-05,train pass,120.00\n2026-11-11,books,36.15\n2026-11-19,dentist,95.00\n2026-11-27,gift,79.20\n","truncated":false} </untrusted-data id="ee2b2751b209fbe4">

→ `create_file` `{"path": "expenses/total.md", "content": "November total: 412.75\n"}`

← {"path":"expenses/total.md","location":"/tmp/enzo-eval-2mn64xrk/Enzo/expenses/total.md","chars":23}

→ `remember` `{"text": "My November expenses total is in expenses/total.md.", "kind": "fact"}`

← {"id":1,"text":"My November expenses total is in expenses/total.md.","replaced":null}

**Enzo:** The November total is 412.75; it's in expenses/total.md.
