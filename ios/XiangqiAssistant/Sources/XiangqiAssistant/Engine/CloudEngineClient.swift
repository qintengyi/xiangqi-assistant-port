import Foundation

// MARK: - Engine Move

/// 云引擎返回的着法
struct EngineMove: Codable {
    let uci: String
    let scoreCp: Int?
    let scoreMate: Int?
    let depth: Int?
    let pv: [String]?
    let source: String?
    let timeMs: Int?
}

// MARK: - Cloud Engine Client

/// 云引擎 HTTP 客户端：多节点轮询 + 故障转移 + 重试。
/// iOS 版只接云引擎（按用户要求，不跑本地 Pikafish）。
final class CloudEngineClient {
    private let endpoints: [String]
    private let session: URLSession
    private var nextIdx = 0
    private let lock = NSLock()

    init(endpoints: [String] = [
        "http://47.106.203.46:8018",   // A 公网网关（始终可用，chessdb 兜底）
        "http://192.168.1.9:8017",     // B 内网 Pikafish 主力
    ]) {
        self.endpoints = endpoints
        let config = URLSessionConfiguration.default
        config.timeoutIntervalForRequest = 15
        config.timeoutIntervalForResource = 20
        self.session = URLSession(configuration: config)
    }

    /// 请求最佳着法
    func bestMove(fen: String, movetime: Int = 1000) async throws -> EngineMove {
        let ordered = orderedEndpoints()
        var lastErr: Error?
        for ep in ordered {
            do {
                if let move = try await query(endpoint: ep, fen: fen, movetime: movetime) {
                    return move
                }
            } catch {
                lastErr = error
            }
        }
        throw EngineError.allNodesFailed(lastErr)
    }

    private func orderedEndpoints() -> [String] {
        lock.lock(); defer { lock.unlock() }
        var list: [String] = []
        for i in endpoints.indices {
            list.append(endpoints[(nextIdx + i) % endpoints.count])
        }
        nextIdx = (nextIdx + 1) % endpoints.count
        return list
    }

    private func query(endpoint: String, fen: String, movetime: Int) async throws -> EngineMove? {
        let url = URL(string: endpoint.trimmingCharacters(in: CharacterSet(charactersIn: "/")) + "/bestmove")!
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.timeoutInterval = TimeInterval(movetime) / 1000.0 + 8

        let body: [String: Any] = ["fen": fen, "movetime": movetime]
        req.httpBody = try JSONSerialization.data(withJSONObject: body)

        let (data, response) = try await session.data(for: req)
        guard let http = response as? HTTPURLResponse, http.statusCode == 200 else { return nil }
        guard let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let ok = json["ok"] as? Bool, ok,
              let bestmove = json["bestmove"] as? String,
              !bestmove.isEmpty, bestmove != "(none)" else { return nil }

        let depth = json["depth"] as? Int
        // 老版本节点（如局域网主力节点）不返回 source 字段，需按 depth 推断：
        // depth>0 说明经过真实搜索，depth==0 是 chessdb 兜底
        let explicitSource = json["source"] as? String
        let source = explicitSource ?? ((depth ?? 0) > 0 ? "pikafish" : "chessdb")

        return EngineMove(
            uci: bestmove.trimmingCharacters(in: CharacterSet(charactersIn: "\0")),
            scoreCp: json["score_cp"] as? Int,
            scoreMate: json["score_mate"] as? Int,
            depth: depth,
            pv: json["pv"] as? [String],
            source: source,
            timeMs: json["time_ms"] as? Int
        )
    }
}

enum EngineError: LocalizedError {
    case allNodesFailed(Error?)

    var errorDescription: String? {
        switch self {
        case .allNodesFailed(let err):
            return "所有云引擎节点均不可用\(err.map { ": \($0.localizedDescription)" } ?? "")"
        }
    }
}
