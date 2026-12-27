// Trials only: the shared book, alone, on this computer. node board_server.mjs <port>
import { createServer } from "node:http";
import { createBoard } from "../board.mjs";
import { readBody } from "../hub/gateway.mjs";

const board = createBoard();
createServer(async (request, response) => {
  let [status, value] = [200, null];
  try { value = await board[{ "/sync": "sync", "/wait": "wait" }[request.url]](await readBody(request)); } catch (error) { status = 400; value = { error: error.message }; }
  response.writeHead(status, { "Content-Type": "application/json" });
  response.end(JSON.stringify(value));
}).listen(Number(process.argv[2]), "127.0.0.1", () => console.log("shared book ready"));
