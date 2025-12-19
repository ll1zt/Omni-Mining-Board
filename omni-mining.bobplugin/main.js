function supportLanguages() {
  return [
    "auto",
    "zh-Hans",
    "zh-Hant",
    "en",
    "ja",
    "ko",
    "fr",
    "de",
    "es",
    "it",
    "ru",
  ];
}

function translate(query, completion) {
  const text = query.text;
  const apiUrl = $option.apiUrl;

  $http.request({
    method: "POST",
    url: apiUrl,
    header: {
      "Content-Type": "application/json",
    },
    body: {
      text: text,
      source: "Bob (macOS)",
    },
    handler: function (resp) {
      if (resp.error) {
        // 网络或服务器连接错误
        completion({
          error: {
            type: "network",
            message:
              "无法连接到 Omni-Mining Board: " +
              (resp.error.message || "请检查服务是否启动"),
            addition: JSON.stringify(resp.error),
          },
        });
      } else {
        const data = resp.data;
        // 根据你提供的 API 响应逻辑处理
        if (data && data.status === "queued") {
          completion({
            result: {
              from: query.detectFrom,
              to: query.detectTo,
              toParagraphs: ["✅ 已成功添加到 Inbox"],
            },
          });
        } else if (data && data.status === "duplicate") {
          completion({
            result: {
              from: query.detectFrom,
              to: query.detectTo,
              toParagraphs: ["⚠️ 内容已存在，无需重复添加"],
            },
          });
        } else {
          // 其他 API 错误
          completion({
            error: {
              type: "api",
              message: "服务响应异常: " + JSON.stringify(data),
              addition: JSON.stringify(data),
            },
          });
        }
      }
    },
  });
}

exports.supportLanguages = supportLanguages;
exports.translate = translate;
