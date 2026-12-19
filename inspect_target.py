"""Local diagnostic only; prints selected controls and candidate model labels."""
import uiautomation as auto
from chatgpt_ui import ChatGPTWindow

def main():
    auto.InitializeUIAutomationInCurrentThread()
    try:
        win = ChatGPTWindow.find()
        if win is None:
            print('ChatGPT window not found')
            return
        print('Window title:', win.window.Name)
        def inspect(ctrl):
            name = (ctrl.Name or '').strip()
            if not name or len(name) > 150:
                return True
            try:
                if ctrl.GetSelectionItemPattern().IsSelected:
                    print('Selected item:', name)
            except Exception:
                pass
            if ctrl.ControlTypeName == 'ButtonControl' and any(
                    key in name.lower() for key in ('gpt', 'thinking', '思考', '模型', 'model', 'reasoning')):
                print('Model button candidate:', name)
            return True
        win._walk(inspect)
    finally:
        auto.UninitializeUIAutomationInCurrentThread()

if __name__ == '__main__':
    main()
