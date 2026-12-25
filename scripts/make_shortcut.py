#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成一个 iOS 快捷指令（未签名 binary plist）：放纸源 · 更新。

一次运行 = 一次 POST（repository_dispatch，204 立刻返回），内容随便混在一起：
    要加的项目：写 GitHub 链接（语法同 ipalinks.txt，可带 关键字 / -排除词 / # beta）
    要删的项目：另起一行写「删除 名字」，多个名字用空格 / 逗号 / 顿号隔开

例（一次输入里同时加和删）：
    https://github.com/owner/newrepo  Reza.ipa
    删除 YouTube, ytkace

Action 里由 workflow 把输入写进 inbox.txt，再走和手工改 inbox.txt 一样的路：
链接行并入 ipalinks.txt，`删除 名字` 行从 ipalinks.txt 删掉对应项目。

用法:
    python3 scripts/make_shortcut.py scripts
    python3 scripts/make_shortcut.py scripts   # 写到 scripts/（仓库里的快捷指令就放这）

生成后要签名才能导入 iOS 15+（文件头必须是 AEA1）：
    curl --fail --form 'file=@放纸源·更新.shortcut' --output out.shortcut \
         https://sign.shortcuty.app/api/v1/sign
"""
import os
import plistlib
import sys
import uuid

DISPATCH = "https://api.github.com/repos/phyasiko/ipa-source/dispatches"
USER_AGENT = "Shortcut-ipa-source"
PAT_ACTION_INDEX = 1  # WFWorkflowActions 里 PAT 那个「文本」动作的下标（0 是注释）

SPEC = {
    "file": "放纸源·更新.shortcut",
    "name": "放纸源 · 更新",
    "prompt": (
        "粘贴要加的项目链接（一行一个，可带关键字）；要删的另起一行写「删除 名字」，"
        "多个名字用空格或逗号隔开。\n"
        "例：\n"
        "https://github.com/owner/repo  YouTube -iOS16\n"
        "删除 Reza, ytkace"
    ),
    "done": "✅ 已推送\n约 1 分钟后看 APPS.md 的结果",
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


def build_shortcut() -> dict:
    u_pat, u_input, u_post = uid(), uid(), uid()

    actions = [action("is.workflow.actions.comment", {
        "WFCommentActionText": "放纸源 · 更新：一次 POST 到 GitHub，加和删写在同一段输入里，剩下交给 Action",
    })]
    # 0) 注释（上面第 1 个）→ 索引 1 是 PAT 文本，导入问题时填它
    actions.append(action("is.workflow.actions.gettext", {
        "WFTextActionText": "在这里填你的 GitHub PAT",
        "UUID": u_pat,
        "CustomOutputName": "PAT",
    }))
    actions.append(action("is.workflow.actions.ask", {
        "WFAskActionPrompt": SPEC["prompt"],
        "WFInputType": "Text",
        "WFAskActionDefaultAnswer": "",
        "UUID": u_input,
        "CustomOutputName": "内容",
    }))
    # text 原样整段送过去（不再分 op）：Action 里按行区分链接和「删除 名字」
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
                ("text", text_with("\ufffc", att_output(u_input, "内容"))),
            ]),
        ]),
        "UUID": u_post,
        "CustomOutputName": "响应",
    }))
    actions.append(action("is.workflow.actions.showresult", {
        "Text": SPEC["done"],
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
        "WFWorkflowName": SPEC["name"],
        "WFWorkflowOutputContentItemClasses": [],
        "WFWorkflowTypes": [],
    }


def main() -> int:
    outdir = sys.argv[1] if len(sys.argv) > 1 else "."
    os.makedirs(outdir, exist_ok=True)
    path = os.path.join(outdir, SPEC["file"])
    with open(path, "wb") as f:
        f.write(plistlib.dumps(build_shortcut(), fmt=plistlib.FMT_BINARY))
    print("written:", path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
