package configuration

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

const MaxProfileBytes = 128 << 10
const MaxArtifactBytes = 512 << 10

var ErrNotFound = errors.New("revision not found")

type Revision struct {
	ID             int64     `json:"id"`
	CreatedAt      time.Time `json:"created_at"`
	CreatedBy      *int64    `json:"created_by,omitempty"`
	Description    string    `json:"description"`
	ProfileSHA256  string    `json:"profile_sha256"`
	OpenSIPSSHA256 string    `json:"opensips_sha256"`
}

type Draft struct {
	Revision
	Profile   json.RawMessage `json:"profile"`
	OpenSIPS  string          `json:"opensips_config"`
}

type Store struct{ Pool *pgxpool.Pool }

func digest(data []byte) string {
	sum := sha256.Sum256(data)
	return hex.EncodeToString(sum[:])
}

func (s Store) Create(ctx context.Context, actor int64, description string, profile []byte, artifact string) (Revision, error) {
	var revision Revision
	err := s.Pool.QueryRow(ctx, `
		WITH created AS (
			INSERT INTO luminor.configuration_revisions
				(created_by, description, profile, profile_sha256, opensips_config, opensips_sha256)
			VALUES ($1, $2, $3, $4, $5, $6)
			RETURNING id, created_at, created_by, description, profile_sha256, opensips_sha256
		), audited AS (
			INSERT INTO luminor.audit_events (actor_id, event_type, configuration_revision_id)
			SELECT created_by, 'config.draft.create', id FROM created
		)
		SELECT id, created_at, created_by, description, profile_sha256, opensips_sha256 FROM created`,
		actor, description, profile, digest(profile), artifact, digest([]byte(artifact))).
		Scan(&revision.ID, &revision.CreatedAt, &revision.CreatedBy, &revision.Description,
			&revision.ProfileSHA256, &revision.OpenSIPSSHA256)
	return revision, err
}

func (s Store) Get(ctx context.Context, id int64) (Draft, error) {
	var draft Draft
	var profile []byte
	err := s.Pool.QueryRow(ctx, `
		SELECT id, created_at, created_by, description, profile_sha256, opensips_sha256, profile, opensips_config
		FROM luminor.configuration_revisions WHERE id = $1`, id).
		Scan(&draft.ID, &draft.CreatedAt, &draft.CreatedBy, &draft.Description,
			&draft.ProfileSHA256, &draft.OpenSIPSSHA256, &profile, &draft.OpenSIPS)
	if errors.Is(err, pgx.ErrNoRows) {
		return draft, ErrNotFound
	}
	draft.Profile = json.RawMessage(profile)
	return draft, err
}

func (s Store) List(ctx context.Context, before int64) ([]Revision, error) {
	revisions := make([]Revision, 0)
	rows, err := s.Pool.Query(ctx, `
		SELECT id, created_at, created_by, description, profile_sha256, opensips_sha256
		FROM luminor.configuration_revisions WHERE $1 = 0 OR id < $1
		ORDER BY id DESC LIMIT 50`, before)
	if err != nil {
		return revisions, err
	}
	defer rows.Close()
	for rows.Next() {
		var revision Revision
		if err := rows.Scan(&revision.ID, &revision.CreatedAt, &revision.CreatedBy,
			&revision.Description, &revision.ProfileSHA256, &revision.OpenSIPSSHA256); err != nil {
			return revisions, err
		}
		revisions = append(revisions, revision)
	}
	return revisions, rows.Err()
}
