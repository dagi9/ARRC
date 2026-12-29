lines = open("arrc/core/resource_governor.py").readlines()
for i, line in enumerate(lines):
    if "```INSERT INTO admission_decisions" in line:
        print(f"Line {i+1}: {repr(line)}")
        lines[i] = line.replace("```INSERT INTO admission_decisions", "\u201dINSERT INTO admission_decisions")
        print(f"Changed to: {repr(lines[i])}")
        break
open("arrc/core/resource_governor.py", "w").writelines(lines)
print("Done")
