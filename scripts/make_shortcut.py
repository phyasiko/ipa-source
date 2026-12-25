#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成两个 iOS 快捷指令（未签名 binary plist）：·添加 与 ·删除。

用法:
    python3 scripts/make_shortcut.py 输出目录
    python3 scripts/make_shortcut.py      # 默认写到当前目录

每个快捷指令只发 **一次** HTTP 请求（repository_dispatch，204 立刻返回）：
    1. 文本：PAT（导入时填一次，之后存在快捷指令里）
    2. 问你要输入的东西
    3. POST https://api.github.com/repos/phyasiko/ipa-source/dispatches
       body: {"event_type":"shortcut","client_payload":{"op":"add|del","text":"<输入>"}}
    4. 显示「已推送」

Action 里由 workflow 把 text 写进 inbox.txt，再走和手工改 inbox.txt 一样的路：
    加 → 链接并进 ipalinks.txt；删除 → 从 ipalinks.txt 删掉对应应用。

生成后要签名才能导入 iOS 15+（文件头必须是 AEA1）：
    curl --fail --form 'file=@放纸源·添加.shortcut' --output out.shortcut \
         https://sign.shortcuty.app/api/v1/sign
"""
import os
import plistlib
import sys
import uuid

DISPATCH = "https://api.github.com/repos/phyasiko/ipa-source/dispatches"
USER_AGENT = "Shortcut-ipa-source"
PAT_ACTION_INDEX = 1  # WFWorkflowActions 里 PAT 那个「文本」动作的下标（0 是注释）

SPECS = {
    "add": {
        "file": "放纸源·添加.shortcut",
        "name": "放纸源 · 添加",
        "prompt": "粘贴链接和自定义项（一行一个，例如：\nhttps://github.com/owner/repo  YouTube -iOS16）",
        "done": "✅ 已推送添加\n约 1 分钟后看 APPS.md 的结果",
    },
    "del": {
        "file": "放纸源·删除.shortcut",
        "name": "放纸源 · 删除",
        "prompt": "要删除的应用名（可多个，空格 / 逗号 / 换行分开，如：YouTube Reza）",
        "done": "✅ 已推送删除\n约 1 分钟后看 APPS.md 的结果",
    },
}


def uid():
    return str(uuid.uuid4()).upper()


def action(identifier, params):
    return {"WFWorkflowActionIdentifier": identifier,
            "WFWorkflowActionParameters": params}


def text_token(s, attachments=None):
    return {"Value": {"string": s, "attachmentsByRange": attachments or {}},
            "WFSerializationType": "WFTextTokenString"}


def att_output(uuid_, name):
    return {"Type": "ActionOutput", "OutputName": name, "OutputUUID": uuid_,
            "Aggrandizements": []}


def text_with(s, att):
    """s 里有一个 \\ufffc 占位符，att 是要插进去的附件（变量）"""
    pos = s.index("\ufffc")
    return text_token(s, {"{%d, 1}" % pos: att})


def _dict_items(pairs):
    """WFDictionaryFieldValueItems。pairs 的 value: str / 文本 token / list（嵌套字典）。"""
    items = []
    for k, v in pairs:
        if isinstance(v, list):
            # 嵌套字典：Shortcuts 要套两层 WFDictionaryFieldValue（cherri 源码 shortcutgen.go 确认）
            inner = {"WFDictionaryFieldValueItems": _dict_items(v)}
            v = {"WFSerializationType": "WFDictionaryFieldValue",
                 "Value": {"WFSerializationType": "WFDictionaryFieldValue",
                           "Value": inner}}
            items.append({"WFItemType": 1, "WFKey": text_token(k), "WFValue": v})
        else:
            if isinstance(v, str):
                v = text_token(v)
            items.append({"WFItemType": 0, "WFKey": text_token(k), "WFValue": v})
    return items


def dict_field(pairs):
    return {"Value": {"WFDictionaryFieldValueItems": _dict_items(pairs)},
            "WFSerializationType": "WFDictionaryFieldValue"}


def build_shortcut(op: str) -> dict:
    sp = SPECS[op]
    u_pat, u_input, u_post = uid(), uid(), uid()

    actions = [action("is.workflow.actions.comment", {
        "WFCommentActionText": "放纸源 · %s：一次 POST 到 GitHub，剩下交给 Action" %
                               ("添加" if op == "add" else "删除"),
    })]
    # 0) 注释（上面第 1 个）→ 索引 1 是 PAT 文本，导入问题时填它
    actions.append(action("is.workflow.actions.gettext", {
        "WFTextActionText": "在这里填你的 GitHub PAT",
        "UUID": u_pat,
        "CustomOutputName": "PAT",
    }))
    actions.append(action("is.workflow.actions.ask", {
        "WFAskActionPrompt": sp["prompt"],
        "WFInputType": "Text",
        "WFAskActionDefaultAnswer": "",
        "UUID": u_input,
        "CustomOutputName": "内容",
    }))
    actions.append(action("is.workflow.actions.downloadurl", {
        "WFURL": DISPATCH,
        "WFHTTPMethod": "POST",
        "WFHTTPHeaders": dict_field([
            ("Authorization", text_with("Bearer \ufffc", att_output(u_pat, "PAT"))),
            ("Accept", "application/vnd.github+json"),
            ("Content-Type", "application/json"),
            ("User-Agent", USER_AGENT),
        ]),
        "WFHTTPBodyType": "JSON",
        "WFJSONValues": dict_field([
            ("event_type", "shortcut"),
            ("client_payload", [
                ("op", op),
                ("text", text_with("\ufffc", att_output(u_input, "内容"))),
            ]),
        ]),
        "UUID": u_post,
        "CustomOutputName": "响应",
    }))
    actions.append(action("is.workflow.actions.showresult", {
        "Text": sp["done"],
    }))

    return {
        "WFWorkflowActions": actions,
        "WFWorkflowClientVersion": "2700.0.4",
        "WFWorkflowHasOutputFallback": False,
        "WFWorkflowIcon": {"WFWorkflowIconGlyphNumber": 59511,
                           "WFWorkflowIconStartColor": 4282601983},
        "WFWorkflowImportQuestions": [{
            "ActionIndex": PAT_ACTION_INDEX,
            "Category": "Parameter",
            "DefaultValue": "",
            "ParameterKey": "WFTextActionText",
            "Text": "填入你的 GitHub PAT（Fine-grained，本仓库 Contents: Read and write）",
        }],
        "WFWorkflowMinimumClientVersion": 900,
        "WFWorkflowMinimumClientVersionString": "900",
        "WFWorkflowName": sp["name"],
        "WFWorkflowOutputContentItemClasses": [],
        "WFWorkflowTypes": [],
    }


def main() -> int:
    outdir = sys.argv[1] if len(sys.argv) > 1 else "."
    os.makedirs(outdir, exist_ok=True)
    for op, sp in SPECS.items():
        path = os.path.join(outdir, sp["file"])
        with open(path, "wb") as f:
            f.write(plistlib.dumps(build_shortcut(op), fmt=plistlib.FMT_BINARY))
        print("written:", path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
