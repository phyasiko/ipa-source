#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成「放纸源 · 快捷添加」.shortcut（Apple binary plist，未签名）。

用法:
    python3 scripts/make_shortcut.py 输出.shortcut

生成后还要签名才能导入 iOS 15+（文件头必须是 AEA1），签名可以：
    curl --fail --form 'file=@输出.shortcut' --output 已签名.shortcut \
         https://sign.shortcuty.app/api/v1/sign

流程:
    1. 文本：PAT（导入时填一次，存在快捷指令里，之后不用再填）
    2. 询问输入：链接 + 自定义项（多行）
    3. GET  inbox.txt 的 sha
    4. Base64 编码输入内容
    5. PUT 覆盖 inbox.txt（message / content / sha）
    6. 显示结果
"""
import plistlib, sys, uuid

OUT = sys.argv[1] if len(sys.argv) > 1 else "放纸源快捷添加.shortcut"

REPO_API = "https://api.github.com/repos/phyasiko/ipa-source/contents/inbox.txt"
USER_AGENT = "Shortcut-ipa-source"
PAT_PLACEHOLDER = "在这里填你的 GitHub PAT"
PAT_ACTION_INDEX = 1  # WFWorkflowActions 里 PAT 那个「文本」动作的下标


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


def dict_field(items):
    out = []
    for k, v in items:
        if isinstance(v, str):
            v = text_token(v)
        out.append({"WFItemType": 0, "WFKey": text_token(k), "WFValue": v})
    return {"Value": {"WFDictionaryFieldValueItems": out},
            "WFSerializationType": "WFDictionaryFieldValue"}


def text_with(s, att):
    """s 里有一个 \\ufffc 占位符，att 是要插入的附件"""
    pos = s.index("\ufffc")
    return text_token(s, {"{%d, 1}" % pos: att})


actions = []

U_PAT = uid()
U_INPUT = uid()
U_TEXT = uid()
U_GET = uid()
U_SHA = uid()
U_B64 = uid()
U_PUT = uid()

actions.append(action("is.workflow.actions.comment", {
    "WFCommentActionText": "放纸源 · 快捷添加：把链接和自定义项写进 inbox.txt，Action 会自动并入 ipalinks.txt",
}))

# 1) PAT 文本（导入时会问一次，之后固定存在快捷指令里）
actions.append(action("is.workflow.actions.gettext", {
    "WFTextActionText": PAT_PLACEHOLDER,
    "UUID": U_PAT,
    "CustomOutputName": "PAT",
}))

# 2) 问输入（多行文本）
actions.append(action("is.workflow.actions.ask", {
    "WFAskActionPrompt": "粘贴链接和自定义项（每行一个，例如：\nhttps://github.com/owner/repo  YouTube -iOS16）",
    "WFInputType": "Text",
    "WFAskActionDefaultAnswer": "",
    "UUID": U_INPUT,
    "CustomOutputName": "链接",
}))

# 3) 输入 + 换行，作为 inbox.txt 的内容
actions.append(action("is.workflow.actions.gettext", {
    "WFTextActionText": text_token("\ufffc\n", {"{0, 1}": att_output(U_INPUT, "链接")}),
    "UUID": U_TEXT,
    "CustomOutputName": "文本",
}))

# 4) GET inbox.txt（要它的 sha 才能覆盖）
actions.append(action("is.workflow.actions.downloadurl", {
    "WFURL": REPO_API,
    "WFHTTPMethod": "GET",
    "WFHTTPHeaders": dict_field([
        ("Authorization", text_with("Bearer \ufffc", att_output(U_PAT, "PAT"))),
        ("Accept", "application/vnd.github+json"),
        ("User-Agent", USER_AGENT),
    ]),
    "UUID": U_GET,
    "CustomOutputName": "inbox.json",
}))

# 5) 取 sha
actions.append(action("is.workflow.actions.getvalueforkey", {
    "WFGetDictionaryValueType": "Value",
    "WFDictionaryKey": "sha",
    "WFInput": {"Value": att_output(U_GET, "inbox.json"),
                "WFSerializationType": "WFTextTokenAttachment"},
    "UUID": U_SHA,
    "CustomOutputName": "sha",
}))

# 6) Base64 编码文本
actions.append(action("is.workflow.actions.base64encode", {
    "WFEncodeMode": "Encode",
    "WFInput": {"Value": att_output(U_TEXT, "文本"),
                "WFSerializationType": "WFTextTokenAttachment"},
    "UUID": U_B64,
    "CustomOutputName": "b64",
}))

# 7) PUT 覆盖 inbox.txt
actions.append(action("is.workflow.actions.downloadurl", {
    "WFURL": REPO_API,
    "WFHTTPMethod": "PUT",
    "WFHTTPHeaders": dict_field([
        ("Authorization", text_with("Bearer \ufffc", att_output(U_PAT, "PAT"))),
        ("Accept", "application/vnd.github+json"),
        ("User-Agent", USER_AGENT),
    ]),
    "WFHTTPBodyType": "JSON",
    "WFJSONValues": dict_field([
        ("message", "inbox: 从快捷指令添加"),
        ("content", text_with("\ufffc", att_output(U_B64, "b64"))),
        ("sha", text_with("\ufffc", att_output(U_SHA, "sha"))),
    ]),
    "UUID": U_PUT,
    "CustomOutputName": "put.json",
}))

# 8) 显示结果
actions.append(action("is.workflow.actions.showresult", {
    "Text": text_with("✅ 已写入 inbox.txt，Action 会自动并入 ipalinks.txt\n\ufffc",
                      att_output(U_PUT, "put.json")),
}))

# 导入时问 PAT，填进第 1 个动作（文本）
import_questions = [{
    "ActionIndex": PAT_ACTION_INDEX,
    "Category": "Parameter",
    "DefaultValue": "",
    "ParameterKey": "WFTextActionText",
    "Text": "填入你的 GitHub PAT（Fine-grained，仅本仓库 Contents: Read and write）",
}]

d = {
    "WFWorkflowActions": actions,
    "WFWorkflowClientVersion": "2700.0.4",
    "WFWorkflowHasOutputFallback": False,
    "WFWorkflowIcon": {"WFWorkflowIconGlyphNumber": 59511,
                       "WFWorkflowIconStartColor": 4282601983},
    "WFWorkflowImportQuestions": import_questions,
    "WFWorkflowMinimumClientVersion": 900,
    "WFWorkflowMinimumClientVersionString": "900",
    "WFWorkflowName": "放纸源 · 快捷添加",
    "WFWorkflowOutputContentItemClasses": [],
    "WFWorkflowTypes": [],
}
with open(OUT, "wb") as f:
    f.write(plistlib.dumps(d, fmt=plistlib.FMT_BINARY))
print("written:", OUT, len(actions), "actions")
