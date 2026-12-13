"""Run via docker exec inside the desktop, no agent or model access."""
import json
import subprocess
import sys
import time


class Refused(Exception):
    pass


def require(condition):
    if not condition:
        raise Refused()


def matches_row(row, name):
    return row == name or (row.startswith(name) and row[len(name):len(name)+1].isspace())


def children(n):
    for i in range(n.get_child_count()):
        child = n.get_child_at_index(i)
        if child:
            yield child


def find_controls(frame, name):
    selected, headers, editors, buttons = [], [], [], []
    top = frame.get_extents(A.CoordType.SCREEN).y

    def visit(node, depth):
        if depth > 26:
            return
        role = node.get_role()
        if role == A.Role.LIST:
            if node.get_name() == "Chats":
                selected.extend(row for row in children(node) if row.get_state_set().contains(A.StateType.SELECTED))
            return
        if role == A.Role.TEXT and node.get_name() == name:
            if node.get_state_set().contains(A.StateType.EDITABLE):
                editors.append(node)
        elif role == A.Role.LABEL and node.get_name() == name:
            box = node.get_extents(A.CoordType.SCREEN)
            if box.width > 0 and 0 <= box.y-top < 60:
                headers.append(node)
        elif role == A.Role.PUSH_BUTTON and node.get_name() in ("Send(S)", "Send"):
            buttons.append(node)
        for child in children(node):
            visit(child, depth+1)

    visit(frame, 0)
    require(len(selected) == len(editors) == len(buttons) == 1 and headers)
    return selected[0], headers[-1], editors[0], buttons[0]


def check(frame, controls, name, draft):
    selected, title, editor, button = controls
    for node in (frame, *controls):
        node.clear_cache()
    require(frame.get_state_set().contains(A.StateType.ACTIVE))
    require(selected.get_state_set().contains(A.StateType.SELECTED))
    require(matches_row(selected.get_name(), name))
    require(title.get_name() == name == editor.get_name())
    require(editor.get_state_set().contains(A.StateType.FOCUSED))
    require(editor.get_text(0, -1).replace("\u2029", "\n") == draft)
    require(button.get_state_set().contains(A.StateType.ENABLED) == bool(draft))
    pid = subprocess.check_output(["xdotool", "getactivewindow", "getwindowpid"], timeout=2)
    require(int(pid) == frame.get_process_id())


def execute(data):
    A.init()
    apps = [n for n in children(A.get_desktop(0)) if n.get_name() == "wechat"]
    require(len(apps) == 1)
    frames = [n for n in children(apps[0]) if n.get_role() == A.Role.FRAME and
              n.get_state_set().contains(A.StateType.ACTIVE)]
    require(len(frames) == 1)
    frame = frames[0]
    name = data["name"]
    require(bool(name))
    controls = find_controls(frame, name)
    check(frame, controls, name, "")
    text = data.get("text")
    if not text:
        return
    # Keep the clipboard owner in the foreground and reap it, even on refusal.
    clip = subprocess.Popen(["xclip", "-selection", "clipboard", "-quiet", "-in"],
                            stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        clip.stdin.write(text.encode())
        clip.stdin.close()
        time.sleep(0.15)
        require(clip.poll() is None)
        check(frame, controls, name, "")
        subprocess.run(["xdotool", "key", "ctrl+v"], check=True, timeout=2)
        time.sleep(0.25)
        check(frame, controls, name, text)
        if data.get("preview"):
            subprocess.run(["xdotool", "key", "ctrl+z"], check=True, timeout=2)
            time.sleep(0.2)
            check(frame, controls, name, "")
            return
        subprocess.run(["xdotool", "key", "Return"], check=True, timeout=2)
    finally:
        if clip.poll() is None:
            clip.terminate()
        clip.wait(timeout=2)


if __name__ == "__main__":
    import gi
    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi as A
    try:
        execute(json.load(sys.stdin))
    except Refused:
        sys.exit(42)
