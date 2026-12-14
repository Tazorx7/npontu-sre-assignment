package main

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"log/slog"
	"net/http"
	"os"
	"strconv"
	"time"

	_ "github.com/jackc/pgx/v5/stdlib"
)

type config struct {
	port            string
	databaseURL     string
	maxOpenConns    int
	maxIdleConns    int
	connMaxLifetime time.Duration
	requestTimeout  time.Duration
	slowQueryMS     int
}

func env(key, def string) string {
	if v := os.Getenv(key); v != "" {
		return v
	}
	return def
}

func envInt(key string, def int) int {
	v := os.Getenv(key)
	if v == "" {
		return def
	}
	n, err := strconv.Atoi(v)
	if err != nil {
		return def
	}
	return n
}

func envDuration(key string, def time.Duration) time.Duration {
	v := os.Getenv(key)
	if v == "" {
		return def
	}
	d, err := time.ParseDuration(v)
	if err != nil {
		return def
	}
	return d
}

func loadConfig() config {
	return config{
		port:            env("PORT", "8080"),
		databaseURL:     env("DATABASE_URL", "postgres://app:app@localhost:5432/appdb?sslmode=disable"),
		maxOpenConns:    envInt("DB_MAX_OPEN_CONNS", 5),
		maxIdleConns:    envInt("DB_MAX_IDLE_CONNS", 5),
		connMaxLifetime: envDuration("DB_CONN_MAX_LIFETIME", 5*time.Minute),
		requestTimeout:  envDuration("REQUEST_TIMEOUT", 2*time.Second),
		slowQueryMS:     envInt("SLOW_QUERY_MS", 0),
	}
}

type responseWriter struct {
	http.ResponseWriter
	status int
}

func (rw *responseWriter) WriteHeader(code int) {
	rw.status = code
	rw.ResponseWriter.WriteHeader(code)
}

func requestID(next http.Handler, logger *slog.Logger) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		rid := r.Header.Get("X-Request-ID")
		if rid == "" {
			rid = strconv.FormatInt(time.Now().UnixNano(), 10)
		}
		w.Header().Set("X-Request-ID", rid)
		next.ServeHTTP(w, r.WithContext(context.WithValue(r.Context(), ctxKeyRequestID{}, rid)))
		_ = logger
	})
}

type ctxKeyRequestID struct{}

func getRequestID(ctx context.Context) string {
	v, _ := ctx.Value(ctxKeyRequestID{}).(string)
	return v
}

func writeJSON(w http.ResponseWriter, status int, payload any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(payload)
}

func main() {
	logger := slog.New(slog.NewJSONHandler(os.Stdout, &slog.HandlerOptions{Level: slog.LevelInfo}))
	cfg := loadConfig()

	db, err := sql.Open("pgx", cfg.databaseURL)
	if err != nil {
		logger.Error("db_open_failed", "error", err.Error())
		os.Exit(1)
	}
	db.SetMaxOpenConns(cfg.maxOpenConns)
	db.SetMaxIdleConns(cfg.maxIdleConns)
	db.SetConnMaxLifetime(cfg.connMaxLifetime)

	// Retry DB readiness (handles container startup ordering).
	var pingErr error
	for i := 0; i < 30; i++ {
		ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
		pingErr = db.PingContext(ctx)
		cancel()
		if pingErr == nil {
			break
		}
		logger.Warn("db_not_ready", "attempt", i+1, "error", pingErr.Error())
		time.Sleep(2 * time.Second)
	}
	if pingErr != nil {
		logger.Error("db_ping_failed", "error", pingErr.Error())
		os.Exit(1)
	}

	logger.Info("startup", "port", cfg.port, "db_max_open_conns", cfg.maxOpenConns, "db_max_idle_conns", cfg.maxIdleConns, "request_timeout_ms", cfg.requestTimeout.Milliseconds(), "slow_query_ms", cfg.slowQueryMS)

	mux := http.NewServeMux()

	mux.HandleFunc("GET /healthz", func(w http.ResponseWriter, r *http.Request) {
		writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
	})

	mux.HandleFunc("GET /items", func(w http.ResponseWriter, r *http.Request) {
		start := time.Now()
		rid := getRequestID(r.Context())
		reqCtx, reqCancel := context.WithTimeout(r.Context(), cfg.requestTimeout)
		defer reqCancel()

		query := "SELECT id, name, value FROM items ORDER BY id DESC LIMIT 20"
		if cfg.slowQueryMS > 0 {
			// Intentional contention hook for incident simulation (pg_sleep blocks a pooled connection).
			query = "SELECT id, name, value FROM items, pg_sleep($1) ORDER BY id DESC LIMIT 20"
		}

		var rows *sql.Rows
		var qerr error
		if cfg.slowQueryMS > 0 {
			rows, qerr = db.QueryContext(reqCtx, query, float64(cfg.slowQueryMS)/1000.0)
		} else {
			rows, qerr = db.QueryContext(reqCtx, query)
		}
		if qerr != nil {
			status := http.StatusInternalServerError
			if errors.Is(qerr, context.DeadlineExceeded) {
				status = http.StatusGatewayTimeout
			}
			logger.Error("request_failed",
				"request_id", rid,
				"method", r.Method,
				"path", r.URL.Path,
				"status", status,
				"duration_ms", time.Since(start).Milliseconds(),
				"db_max_open_conns", cfg.maxOpenConns,
				"slow_query_ms", cfg.slowQueryMS,
				"error", qerr.Error(),
			)
			writeJSON(w, status, map[string]string{"error": "failed to fetch items", "request_id": rid})
			return
		}
		defer rows.Close()

		type item struct {
			ID    int    `json:"id"`
			Name  string `json:"name"`
			Value int    `json:"value"`
		}
		var out []item
		for rows.Next() {
			var it item
			if err := rows.Scan(&it.ID, &it.Name, &it.Value); err != nil {
				logger.Error("row_scan_failed", "request_id", rid, "error", err.Error())
				writeJSON(w, http.StatusInternalServerError, map[string]string{"error": "scan failed", "request_id": rid})
				return
			}
			out = append(out, it)
		}
		if err := rows.Err(); err != nil {
			logger.Error("rows_error", "request_id", rid, "error", err.Error())
			writeJSON(w, http.StatusInternalServerError, map[string]string{"error": "rows error", "request_id": rid})
			return
		}

		logger.Info("request_completed",
			"request_id", rid,
			"method", r.Method,
			"path", r.URL.Path,
			"status", http.StatusOK,
			"duration_ms", time.Since(start).Milliseconds(),
			"db_max_open_conns", cfg.maxOpenConns,
			"slow_query_ms", cfg.slowQueryMS,
			"item_count", len(out),
		)
		writeJSON(w, http.StatusOK, map[string]any{"request_id": rid, "items": out})
	})

	handler := requestID(mux, logger)

	srv := &http.Server{Addr: ":" + cfg.port, Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		rw := &responseWriter{ResponseWriter: w, status: 200}
		handler.ServeHTTP(rw, r)
	}), ReadHeaderTimeout: 5 * time.Second}

	logger.Info("listen", "addr", srv.Addr)
	if err := srv.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
		logger.Error("server_error", "error", err.Error())
		os.Exit(1)
	}
}
