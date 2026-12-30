exports.main = async (context, sendResponse) => {
  sendResponse({ statusCode: 200, body: { quote: "Ship it." } });
};
