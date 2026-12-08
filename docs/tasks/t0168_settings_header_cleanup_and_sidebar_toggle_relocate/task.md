# Task spec

## 背景

- 来源：用户提出

- 内容：

    1. 移除冗余页头通栏：
        - 移除当前设置界面最上方占据整行高度的顶部页头通栏（`settings-page-head`，含“设置 / 账户、分组与应用偏好”文字行）；
        - 去掉右上角的“返回邮件”按钮（`<button className="settings-button settings-back">返回邮件</button>`），不再占用单独整行。
    2. 收纳侧栏折叠/展开按钮：
        - 将原本位于设置顶部通栏最左侧的主侧栏折叠/展开按钮（`PanelLeft`，`sidebar-expand-btn`）下移并整合收纳进设置界面的左侧导航栏（`settings-nav`）顶部或合适位置，使布局紧凑合理，避免单为一个小按钮浪费一整行空间。

- 迁移来源：原 p049
