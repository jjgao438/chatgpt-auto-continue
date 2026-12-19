"""Read-only target diagnostic; does not inspect models or draft contents."""
import uiautomation as auto
import config
from chatgpt_ui import ChatGPTWindow


def main():
    auto.InitializeUIAutomationInCurrentThread()
    try:
        win = ChatGPTWindow.find()
        if win is None:
            print('ChatGPT window not found')
            return
        settings = config.load_settings()
        if settings.get('mode') == 'scheduled':
            print(win.inspect_target(settings['target_title']))
        else:
            print(win.inspect_new_chat())
    finally:
        auto.UninitializeUIAutomationInCurrentThread()


if __name__ == '__main__':
    main()