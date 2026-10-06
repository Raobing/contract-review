/**
 * @file database-check.js
 * @brief 数据库 Schema 校验与重建脚本,启动时幂等创建所有业务表
 *
 * 核心职责：
 * - 检测并创建缺失的数据表(users/contracts/contract_versions/contract_groups/qa_history/focused_reviews/law_versions/standard_clauses/review_templates/template_versions)
 * - 通过 ensureColumn 幂等补齐向量库与法律时效性字段
 * - 调用 ensureVectorStore 初始化向量检索相关表
 *
 * 关键实现：
 * - resetAndRebuildDatabase 采用"不存在则创建"策略,避免破坏已有数据
 * - ensureColumn 封装 hasColumn 检测,缺失时执行 addColumn 回调
 * - 失败时调用 process.exit(1) 终止进程,避免带病启动
 *
 * 依赖关系：
 * - 上游：database(Knex 实例)、services/vectorStore
 * - 下游：被 index.js 在 startServer 中调用
 */

const db = require('./database');
const { ensureVectorStore } = require('./services/vectorStore');

async function ensureColumn(tableName, columnName, addColumn) {
  const exists = await db.schema.hasColumn(tableName, columnName);
  if (!exists) {
    console.log(`[DB Init] Adding ${tableName}.${columnName}...`);
    await db.schema.table(tableName, addColumn);
  }
}

async function resetAndRebuildDatabase() {
  console.log('[DB Init] Starting database schema verification and rebuild...');
  try {
    const hasUsersTable = await db.schema.hasTable('users');
    if (!hasUsersTable) {
        console.log('[DB Init] Creating new `users` table...');
        await db.schema.createTable('users', (table) => {
            table.increments('id').primary();
            table.string('fingerprint_id').notNullable().unique();
            table.string('tenant_id', 64).notNullable().defaultTo('default');
            table.string('role', 32).notNullable().defaultTo('reviewer');
            table.string('status', 32).notNullable().defaultTo('active');
            table.timestamps(true, true);
        });
        console.log('[DB Init] New `users` table created successfully.');
    }
    await ensureColumn('users', 'tenant_id', (table) => table.string('tenant_id', 64).notNullable().defaultTo('default'));
    await ensureColumn('users', 'department_id', (table) => table.integer('department_id').unsigned());
    await ensureColumn('users', 'username', (table) => table.string('username', 128));
    await ensureColumn('users', 'display_name', (table) => table.string('display_name', 128));
    await ensureColumn('users', 'password_hash', (table) => table.string('password_hash', 512));
    await ensureColumn('users', 'role', (table) => table.string('role', 32).notNullable().defaultTo('reviewer'));
    await ensureColumn('users', 'status', (table) => table.string('status', 32).notNullable().defaultTo('active'));
    await ensureColumn('users', 'last_login_at', (table) => table.timestamp('last_login_at'));
    await ensureColumn('users', 'failed_login_count', (table) => table.integer('failed_login_count').notNullable().defaultTo(0));
    await ensureColumn('users', 'locked_until', (table) => table.timestamp('locked_until'));
    await ensureColumn('users', 'password_changed_at', (table) => table.timestamp('password_changed_at'));

    const hasRefreshTokensTable = await db.schema.hasTable('refresh_tokens');
    if (!hasRefreshTokensTable) {
      console.log('[DB Init] Creating new `refresh_tokens` table...');
      await db.schema.createTable('refresh_tokens', (table) => {
        table.uuid('id').primary();
        table.integer('user_id').unsigned().notNullable().references('id').inTable('users').onDelete('CASCADE');
        table.string('tenant_id', 64).notNullable().defaultTo('default');
        table.string('token_hash', 128).notNullable().unique();
        table.string('user_agent', 512);
        table.string('ip_address', 64);
        table.timestamp('expires_at').notNullable();
        table.timestamp('revoked_at');
        table.timestamps(true, true);
        table.index(['user_id', 'revoked_at']);
        table.index(['tenant_id', 'expires_at']);
      });
    }

    const hasTenantsTable = await db.schema.hasTable('tenants');
    if (!hasTenantsTable) {
      console.log('[DB Init] Creating new `tenants` table...');
      await db.schema.createTable('tenants', (table) => {
        table.string('id', 64).primary();
        table.string('name', 128).notNullable();
        table.string('status', 32).notNullable().defaultTo('active');
        table.jsonb('settings');
        table.timestamps(true, true);
      });
      await db('tenants').insert({ id: 'default', name: '默认租户', status: 'active', settings: JSON.stringify({}) });
    }

    const hasDepartmentsTable = await db.schema.hasTable('departments');
    if (!hasDepartmentsTable) {
      console.log('[DB Init] Creating new `departments` table...');
      await db.schema.createTable('departments', (table) => {
        table.increments('id').primary();
        table.string('tenant_id', 64).notNullable().defaultTo('default');
        table.string('name', 128).notNullable();
        table.integer('parent_id').unsigned();
        table.string('status', 32).notNullable().defaultTo('active');
        table.timestamps(true, true);
        table.index(['tenant_id', 'parent_id']);
      });
    }

    const hasRolePermissionsTable = await db.schema.hasTable('role_permissions');
    if (!hasRolePermissionsTable) {
      console.log('[DB Init] Creating new `role_permissions` table...');
      await db.schema.createTable('role_permissions', (table) => {
        table.increments('id').primary();
        table.string('tenant_id', 64).notNullable().defaultTo('default');
        table.string('role', 64).notNullable();
        table.jsonb('permissions').notNullable();
        table.integer('updated_by').unsigned().references('id').inTable('users').onDelete('SET NULL');
        table.timestamps(true, true);
        table.unique(['tenant_id', 'role']);
      });
    }

    const hasContractsTable = await db.schema.hasTable('contracts');
    
    if (hasContractsTable) {
      // Table already exists, so we do nothing.
      // The logic in database.js will handle any necessary column additions.
      console.log('[DB Init] `contracts` table already exists. Skipping creation.');
    } else {
      // Only create the table if it does not exist.
      console.log('[DB Init] Creating new `contracts` table with the latest schema...');
      await db.schema.createTable('contracts', (table) => {
        table.increments('id').primary();
        table.integer('user_id').unsigned().references('id').inTable('users').onDelete('CASCADE');
        table.string('tenant_id', 64).notNullable().defaultTo('default');
        table.string('original_filename').notNullable();
        table.string('storage_path').notNullable();
        table.string('document_key').unique();
        table.string('sensitivity_level', 32).notNullable().defaultTo('internal');
        table.string('perspective'); // To store the user's review perspective (e.g., '甲方')
        table.text('analysis_result'); // To store the JSON result from the AI analysis
        table.text('pre_analysis_data'); // To store the full payload from the pre-analysis/setup step
        table.string('status'); // To track the contract's state (e.g., 'Uploaded', 'Reviewed')
        table.text('pre_analysis_cache'); // Add column to cache pre-analysis results
        table.timestamps(true, true);
      });
      console.log('[DB Init] New `contracts` table created successfully. Schema is now up-to-date.');
    }

    await ensureColumn('contracts', 'analysis_partial_result', (table) => table.text('analysis_partial_result'));
    await ensureColumn('contracts', 'analysis_status', (table) => table.string('analysis_status'));
    await ensureColumn('contracts', 'group_id', (table) => table.integer('group_id').unsigned());
    await ensureColumn('contracts', 'tenant_id', (table) => table.string('tenant_id', 64).notNullable().defaultTo('default'));
    await ensureColumn('contracts', 'department_id', (table) => table.integer('department_id').unsigned());
    await ensureColumn('contracts', 'sensitivity_level', (table) => table.string('sensitivity_level', 32).notNullable().defaultTo('internal'));
    await ensureColumn('contracts', 'lifecycle_status', (table) => table.string('lifecycle_status', 32).notNullable().defaultTo('draft'));
    await ensureColumn('contracts', 'approval_status', (table) => table.string('approval_status', 32).notNullable().defaultTo('not_submitted'));
    await ensureColumn('contracts', 'risk_status', (table) => table.string('risk_status', 32).notNullable().defaultTo('not_reviewed'));
    await ensureColumn('contracts', 'owner_department_id', (table) => table.integer('owner_department_id').unsigned());
    await ensureColumn('contracts', 'storage_provider', (table) => table.string('storage_provider', 32).notNullable().defaultTo('local'));
    await ensureColumn('contracts', 'object_bucket', (table) => table.string('object_bucket', 128));
    await ensureColumn('contracts', 'object_key', (table) => table.string('object_key', 512));
    await ensureColumn('contracts', 'content_type', (table) => table.string('content_type', 128));
    await ensureColumn('contracts', 'file_size', (table) => table.bigInteger('file_size'));
    await ensureColumn('contracts', 'signed_at', (table) => table.timestamp('signed_at'));
    await ensureColumn('contracts', 'effective_date', (table) => table.date('effective_date'));
    await ensureColumn('contracts', 'expiry_date', (table) => table.date('expiry_date'));
    await ensureColumn('contracts', 'archived_at', (table) => table.timestamp('archived_at'));
    await ensureColumn('contracts', 'archived_by', (table) => table.integer('archived_by').unsigned().references('id').inTable('users').onDelete('SET NULL'));

    const hasAnalysisJobsTable = await db.schema.hasTable('analysis_jobs');
    if (!hasAnalysisJobsTable) {
      console.log('[DB Init] Creating new `analysis_jobs` table...');
      await db.schema.createTable('analysis_jobs', (table) => {
        table.uuid('job_id').primary();
        table.integer('contract_id').unsigned().notNullable().references('id').inTable('contracts').onDelete('CASCADE');
        table.integer('user_id').unsigned().references('id').inTable('users').onDelete('SET NULL');
        table.string('tenant_id', 64).notNullable().defaultTo('default');
        table.string('status', 32).notNullable().defaultTo('queued');
        table.string('current_step', 64);
        table.integer('percent').notNullable().defaultTo(0);
        table.text('steps_json');
        table.text('result_json');
        table.text('error_message');
        table.timestamp('started_at').defaultTo(db.fn.now());
        table.timestamp('updated_at').defaultTo(db.fn.now());
        table.timestamp('finished_at');
        table.index(['contract_id', 'status']);
        table.index(['tenant_id', 'updated_at']);
      });
    }

    const hasAuditLogsTable = await db.schema.hasTable('audit_logs');
    if (!hasAuditLogsTable) {
      console.log('[DB Init] Creating new `audit_logs` table...');
      await db.schema.createTable('audit_logs', (table) => {
        table.bigIncrements('id').primary();
        table.string('tenant_id', 64).notNullable().defaultTo('default');
        table.integer('user_id').unsigned().references('id').inTable('users').onDelete('SET NULL');
        table.string('actor_role', 32);
        table.string('action', 128).notNullable();
        table.string('resource_type', 64);
        table.string('resource_id', 128);
        table.string('request_id', 64);
        table.string('ip_address', 64);
        table.string('user_agent', 512);
        table.jsonb('metadata');
        table.timestamp('created_at').defaultTo(db.fn.now());
        table.index(['tenant_id', 'created_at']);
        table.index(['user_id', 'created_at']);
        table.index(['resource_type', 'resource_id']);
      });
    }

    const hasContractVersionsTable = await db.schema.hasTable('contract_versions');
    if (!hasContractVersionsTable) {
      console.log('[DB Init] Creating new `contract_versions` table...');
      await db.schema.createTable('contract_versions', (table) => {
        table.increments('id').primary();
        table.integer('contract_id').unsigned().notNullable().references('id').inTable('contracts').onDelete('CASCADE');
        table.integer('user_id').unsigned().references('id').inTable('users').onDelete('SET NULL');
        table.integer('version_no').notNullable();
        table.string('source_action').notNullable();
        table.string('storage_path');
        table.text('plain_text');
        table.timestamps(true, true);
        table.index(['contract_id', 'version_no']);
      });
    }

    const hasContractGroupsTable = await db.schema.hasTable('contract_groups');
    if (!hasContractGroupsTable) {
      console.log('[DB Init] Creating new `contract_groups` table...');
      await db.schema.createTable('contract_groups', (table) => {
        table.increments('id').primary();
        table.integer('user_id').unsigned().references('id').inTable('users').onDelete('CASCADE');
        table.string('name').notNullable();
        table.text('analysis_result');
        table.string('status');
        table.timestamps(true, true);
      });
    }
    await ensureColumn('contract_groups', 'analysis_result', (table) => table.text('analysis_result'));
    await ensureColumn('contract_groups', 'status', (table) => table.string('status'));

    const hasQaHistoryTable = await db.schema.hasTable('qa_history');
    if (!hasQaHistoryTable) {
        console.log('[DB Init] Creating new `qa_history` table...');
        await db.schema.createTable('qa_history', (table) => {
            table.increments('id').primary();
            table.string('session_id').notNullable().index();
            table.string('role').notNullable();
            table.text('content').notNullable();
            table.integer('contract_id').unsigned().references('id').inTable('contracts').onDelete('SET NULL');
            table.timestamps(true, true);
        });
        console.log('[DB Init] New `qa_history` table created successfully.');
    }

    const hasFocusedReviewsTable = await db.schema.hasTable('focused_reviews');
    if (!hasFocusedReviewsTable) {
        console.log('[DB Init] Creating new `focused_reviews` table...');
        await db.schema.createTable('focused_reviews', (table) => {
            table.increments('id').primary();
            table.integer('contract_id').unsigned().notNullable().references('id').inTable('contracts').onDelete('CASCADE');
            table.integer('user_id').unsigned().references('id').inTable('users').onDelete('SET NULL');
            table.text('source_text').notNullable();
            table.string('question');
            table.string('perspective');
            table.string('contract_type');
            table.string('template_id');
            table.text('result').notNullable(); // JSON string of the focused review result
            table.timestamps(true, true);
            table.index(['contract_id', 'created_at']);
        });
        console.log('[DB Init] New `focused_reviews` table created successfully.');
    }

    const hasApprovalFlowsTable = await db.schema.hasTable('approval_flows');
    if (!hasApprovalFlowsTable) {
      console.log('[DB Init] Creating new `approval_flows` table...');
      await db.schema.createTable('approval_flows', (table) => {
        table.increments('id').primary();
        table.string('tenant_id', 64).notNullable().defaultTo('default');
        table.string('name', 128).notNullable();
        table.string('contract_type', 128);
        table.string('risk_level', 32);
        table.boolean('is_default').notNullable().defaultTo(false);
        table.boolean('is_active').notNullable().defaultTo(true);
        table.jsonb('steps').notNullable();
        table.timestamps(true, true);
        table.index(['tenant_id', 'is_active']);
      });
    }
    await ensureColumn('approval_flows', 'min_amount', (table) => table.decimal('min_amount', 18, 2));
    await ensureColumn('approval_flows', 'max_amount', (table) => table.decimal('max_amount', 18, 2));
    await ensureColumn('approval_flows', 'department_id', (table) => table.integer('department_id').unsigned());
    await ensureColumn('approval_flows', 'risk_conclusion', (table) => table.string('risk_conclusion', 32));

    const hasApprovalInstancesTable = await db.schema.hasTable('approval_instances');
    if (!hasApprovalInstancesTable) {
      console.log('[DB Init] Creating new `approval_instances` table...');
      await db.schema.createTable('approval_instances', (table) => {
        table.increments('id').primary();
        table.string('tenant_id', 64).notNullable().defaultTo('default');
        table.integer('contract_id').unsigned().notNullable().references('id').inTable('contracts').onDelete('CASCADE');
        table.integer('flow_id').unsigned().references('id').inTable('approval_flows').onDelete('SET NULL');
        table.integer('initiator_user_id').unsigned().references('id').inTable('users').onDelete('SET NULL');
        table.string('status', 32).notNullable().defaultTo('running');
        table.integer('current_step').notNullable().defaultTo(1);
        table.jsonb('snapshot').notNullable();
        table.timestamp('submitted_at').defaultTo(db.fn.now());
        table.timestamp('finished_at');
        table.timestamps(true, true);
        table.index(['tenant_id', 'contract_id']);
        table.index(['tenant_id', 'status']);
      });
    }

    const hasApprovalTasksTable = await db.schema.hasTable('approval_tasks');
    if (!hasApprovalTasksTable) {
      console.log('[DB Init] Creating new `approval_tasks` table...');
      await db.schema.createTable('approval_tasks', (table) => {
        table.increments('id').primary();
        table.string('tenant_id', 64).notNullable().defaultTo('default');
        table.integer('instance_id').unsigned().notNullable().references('id').inTable('approval_instances').onDelete('CASCADE');
        table.integer('contract_id').unsigned().notNullable().references('id').inTable('contracts').onDelete('CASCADE');
        table.integer('step_no').notNullable();
        table.string('assignee_type', 32).notNullable().defaultTo('role');
        table.string('assignee_value', 128).notNullable();
        table.integer('assignee_user_id').unsigned().references('id').inTable('users').onDelete('SET NULL');
        table.string('status', 32).notNullable().defaultTo('pending');
        table.text('comment');
        table.timestamp('acted_at');
        table.timestamps(true, true);
        table.index(['tenant_id', 'status']);
        table.index(['contract_id', 'status']);
      });
    }

    const hasApprovalEventsTable = await db.schema.hasTable('approval_events');
    if (!hasApprovalEventsTable) {
      console.log('[DB Init] Creating new `approval_events` table...');
      await db.schema.createTable('approval_events', (table) => {
        table.increments('id').primary();
        table.string('tenant_id', 64).notNullable().defaultTo('default');
        table.integer('instance_id').unsigned().references('id').inTable('approval_instances').onDelete('CASCADE');
        table.integer('task_id').unsigned().references('id').inTable('approval_tasks').onDelete('SET NULL');
        table.integer('contract_id').unsigned().references('id').inTable('contracts').onDelete('CASCADE');
        table.string('event_type', 64).notNullable();
        table.integer('actor_user_id').unsigned().references('id').inTable('users').onDelete('SET NULL');
        table.text('comment');
        table.jsonb('metadata');
        table.timestamp('created_at').defaultTo(db.fn.now());
        table.index(['tenant_id', 'instance_id', 'created_at']);
        table.index(['tenant_id', 'contract_id', 'created_at']);
      });
    }

    const hasContractRiskItemsTable = await db.schema.hasTable('contract_risk_items');
    if (!hasContractRiskItemsTable) {
      console.log('[DB Init] Creating new `contract_risk_items` table...');
      await db.schema.createTable('contract_risk_items', (table) => {
        table.increments('id').primary();
        table.string('tenant_id', 64).notNullable().defaultTo('default');
        table.integer('contract_id').unsigned().notNullable().references('id').inTable('contracts').onDelete('CASCADE');
        table.string('source_type', 32).notNullable().defaultTo('ai_review');
        table.string('severity', 16).notNullable().defaultTo('中');
        table.string('title', 256).notNullable();
        table.text('description');
        table.text('suggestion');
        table.string('status', 32).notNullable().defaultTo('open');
        table.integer('owner_user_id').unsigned().references('id').inTable('users').onDelete('SET NULL');
        table.integer('resolved_by').unsigned().references('id').inTable('users').onDelete('SET NULL');
        table.timestamp('resolved_at');
        table.timestamps(true, true);
        table.index(['tenant_id', 'contract_id']);
        table.index(['tenant_id', 'status']);
      });
    }

    const hasCounterpartiesTable = await db.schema.hasTable('counterparties');
    if (!hasCounterpartiesTable) {
      console.log('[DB Init] Creating new `counterparties` table...');
      await db.schema.createTable('counterparties', (table) => {
        table.increments('id').primary();
        table.string('tenant_id', 64).notNullable().defaultTo('default');
        table.string('name', 256).notNullable();
        table.string('unified_code', 64);
        table.string('legal_representative', 128);
        table.string('company_status', 64);
        table.string('risk_level', 32).notNullable().defaultTo('unknown');
        table.boolean('blacklisted').notNullable().defaultTo(false);
        table.jsonb('risk_profile');
        table.timestamps(true, true);
        table.index(['tenant_id', 'name']);
        table.index(['tenant_id', 'risk_level']);
      });
    }

    const hasContractApplicationsTable = await db.schema.hasTable('contract_applications');
    if (!hasContractApplicationsTable) {
      console.log('[DB Init] Creating new `contract_applications` table...');
      await db.schema.createTable('contract_applications', (table) => {
        table.increments('id').primary();
        table.string('tenant_id', 64).notNullable().defaultTo('default');
        table.integer('applicant_user_id').unsigned().references('id').inTable('users').onDelete('SET NULL');
        table.integer('department_id').unsigned();
        table.integer('counterparty_id').unsigned().references('id').inTable('counterparties').onDelete('SET NULL');
        table.integer('contract_id').unsigned().references('id').inTable('contracts').onDelete('SET NULL');
        table.string('title', 256).notNullable();
        table.string('contract_type', 128);
        table.decimal('amount', 18, 2);
        table.string('currency', 16).defaultTo('CNY');
        table.string('budget_source', 256);
        table.date('expected_sign_date');
        table.string('status', 32).notNullable().defaultTo('draft');
        table.text('purpose');
        table.jsonb('metadata');
        table.timestamps(true, true);
        table.index(['tenant_id', 'status']);
        table.index(['tenant_id', 'applicant_user_id']);
      });
    }

    const hasContractObligationsTable = await db.schema.hasTable('contract_obligations');
    if (!hasContractObligationsTable) {
      console.log('[DB Init] Creating new `contract_obligations` table...');
      await db.schema.createTable('contract_obligations', (table) => {
        table.increments('id').primary();
        table.string('tenant_id', 64).notNullable().defaultTo('default');
        table.integer('contract_id').unsigned().notNullable().references('id').inTable('contracts').onDelete('CASCADE');
        table.string('type', 64).notNullable().defaultTo('milestone');
        table.string('title', 256).notNullable();
        table.text('description');
        table.decimal('amount', 18, 2);
        table.date('due_date');
        table.string('status', 32).notNullable().defaultTo('pending');
        table.integer('owner_user_id').unsigned().references('id').inTable('users').onDelete('SET NULL');
        table.timestamp('completed_at');
        table.timestamps(true, true);
        table.index(['tenant_id', 'contract_id']);
        table.index(['tenant_id', 'status', 'due_date']);
      });
    }

    const hasNotificationTasksTable = await db.schema.hasTable('notification_tasks');
    if (!hasNotificationTasksTable) {
      console.log('[DB Init] Creating new `notification_tasks` table...');
      await db.schema.createTable('notification_tasks', (table) => {
        table.increments('id').primary();
        table.string('tenant_id', 64).notNullable().defaultTo('default');
        table.integer('user_id').unsigned().references('id').inTable('users').onDelete('CASCADE');
        table.string('type', 64).notNullable();
        table.string('title', 256).notNullable();
        table.text('content');
        table.string('resource_type', 64);
        table.integer('resource_id');
        table.string('status', 32).notNullable().defaultTo('unread');
        table.timestamp('read_at');
        table.timestamps(true, true);
        table.index(['tenant_id', 'user_id', 'status']);
      });
    }

    const hasRiskRulesTable = await db.schema.hasTable('risk_rules');
    if (!hasRiskRulesTable) {
      console.log('[DB Init] Creating new `risk_rules` table...');
      await db.schema.createTable('risk_rules', (table) => {
        table.increments('id').primary();
        table.string('tenant_id', 64).notNullable().defaultTo('default');
        table.string('name', 128).notNullable();
        table.string('category', 64).notNullable().defaultTo('contract');
        table.string('target_type', 64).notNullable().defaultTo('contract');
        table.jsonb('condition_json').notNullable();
        table.string('severity', 16).notNullable().defaultTo('medium');
        table.integer('score').notNullable().defaultTo(10);
        table.string('action', 32).notNullable().defaultTo('warn');
        table.boolean('is_active').notNullable().defaultTo(true);
        table.integer('created_by').unsigned().references('id').inTable('users').onDelete('SET NULL');
        table.timestamps(true, true);
        table.index(['tenant_id', 'is_active']);
        table.index(['tenant_id', 'target_type']);
      });
    }

    const hasRiskAssessmentsTable = await db.schema.hasTable('risk_assessments');
    if (!hasRiskAssessmentsTable) {
      console.log('[DB Init] Creating new `risk_assessments` table...');
      await db.schema.createTable('risk_assessments', (table) => {
        table.increments('id').primary();
        table.string('tenant_id', 64).notNullable().defaultTo('default');
        table.integer('contract_id').unsigned().references('id').inTable('contracts').onDelete('CASCADE');
        table.integer('counterparty_id').unsigned().references('id').inTable('counterparties').onDelete('SET NULL');
        table.integer('score').notNullable().defaultTo(0);
        table.string('level', 32).notNullable().defaultTo('low');
        table.string('conclusion', 32).notNullable().defaultTo('pass');
        table.text('summary');
        table.string('status', 32).notNullable().defaultTo('active');
        table.integer('assessed_by').unsigned().references('id').inTable('users').onDelete('SET NULL');
        table.timestamp('assessed_at').defaultTo(db.fn.now());
        table.timestamps(true, true);
        table.index(['tenant_id', 'contract_id']);
        table.index(['tenant_id', 'level']);
        table.index(['tenant_id', 'conclusion']);
      });
    }

    const hasRiskAssessmentItemsTable = await db.schema.hasTable('risk_assessment_items');
    if (!hasRiskAssessmentItemsTable) {
      console.log('[DB Init] Creating new `risk_assessment_items` table...');
      await db.schema.createTable('risk_assessment_items', (table) => {
        table.increments('id').primary();
        table.string('tenant_id', 64).notNullable().defaultTo('default');
        table.integer('assessment_id').unsigned().notNullable().references('id').inTable('risk_assessments').onDelete('CASCADE');
        table.integer('rule_id').unsigned().references('id').inTable('risk_rules').onDelete('SET NULL');
        table.string('source_type', 64).notNullable().defaultTo('rule');
        table.string('title', 256).notNullable();
        table.text('description');
        table.string('severity', 16).notNullable().defaultTo('medium');
        table.integer('score').notNullable().defaultTo(0);
        table.string('action', 32).notNullable().defaultTo('warn');
        table.jsonb('evidence');
        table.timestamps(true, true);
        table.index(['tenant_id', 'assessment_id']);
      });
    }

    const hasRiskActionsTable = await db.schema.hasTable('risk_actions');
    if (!hasRiskActionsTable) {
      console.log('[DB Init] Creating new `risk_actions` table...');
      await db.schema.createTable('risk_actions', (table) => {
        table.increments('id').primary();
        table.string('tenant_id', 64).notNullable().defaultTo('default');
        table.integer('risk_item_id').unsigned().references('id').inTable('contract_risk_items').onDelete('CASCADE');
        table.integer('assessment_item_id').unsigned().references('id').inTable('risk_assessment_items').onDelete('CASCADE');
        table.string('action', 64).notNullable();
        table.text('comment');
        table.integer('actor_user_id').unsigned().references('id').inTable('users').onDelete('SET NULL');
        table.timestamp('created_at').defaultTo(db.fn.now());
        table.index(['tenant_id', 'risk_item_id']);
      });
    }

    const hasRiskExceptionsTable = await db.schema.hasTable('risk_exceptions');
    if (!hasRiskExceptionsTable) {
      console.log('[DB Init] Creating new `risk_exceptions` table...');
      await db.schema.createTable('risk_exceptions', (table) => {
        table.increments('id').primary();
        table.string('tenant_id', 64).notNullable().defaultTo('default');
        table.integer('contract_id').unsigned().references('id').inTable('contracts').onDelete('CASCADE');
        table.integer('risk_item_id').unsigned().references('id').inTable('contract_risk_items').onDelete('SET NULL');
        table.integer('assessment_item_id').unsigned().references('id').inTable('risk_assessment_items').onDelete('SET NULL');
        table.integer('applicant_user_id').unsigned().references('id').inTable('users').onDelete('SET NULL');
        table.text('reason').notNullable();
        table.text('commitment');
        table.string('status', 32).notNullable().defaultTo('pending');
        table.integer('approver_user_id').unsigned().references('id').inTable('users').onDelete('SET NULL');
        table.text('decision_comment');
        table.date('effective_until');
        table.timestamps(true, true);
        table.index(['tenant_id', 'status']);
        table.index(['tenant_id', 'contract_id']);
      });
    }

    const hasSystemJobsTable = await db.schema.hasTable('system_jobs');
    if (!hasSystemJobsTable) {
      console.log('[DB Init] Creating new `system_jobs` table...');
      await db.schema.createTable('system_jobs', (table) => {
        table.increments('id').primary();
        table.string('tenant_id', 64).notNullable().defaultTo('default');
        table.string('type', 64).notNullable();
        table.string('status', 32).notNullable().defaultTo('queued');
        table.integer('progress').notNullable().defaultTo(0);
        table.jsonb('payload');
        table.text('result');
        table.text('error_message');
        table.timestamp('queued_at').defaultTo(db.fn.now());
        table.timestamp('started_at');
        table.timestamp('finished_at');
        table.timestamps(true, true);
        table.index(['tenant_id', 'status']);
        table.index(['type', 'status']);
      });
    }
    await ensureColumn('system_jobs', 'attempts', (table) => table.integer('attempts').notNullable().defaultTo(0));
    await ensureColumn('system_jobs', 'max_attempts', (table) => table.integer('max_attempts').notNullable().defaultTo(3));
    await ensureColumn('system_jobs', 'locked_at', (table) => table.timestamp('locked_at'));
    await ensureColumn('system_jobs', 'locked_by', (table) => table.string('locked_by', 128));
    await ensureColumn('system_jobs', 'created_by', (table) => table.integer('created_by').unsigned().references('id').inTable('users').onDelete('SET NULL'));

    const hasMonitorAlertsTable = await db.schema.hasTable('monitor_alerts');
    if (!hasMonitorAlertsTable) {
      console.log('[DB Init] Creating new `monitor_alerts` table...');
      await db.schema.createTable('monitor_alerts', (table) => {
        table.increments('id').primary();
        table.string('tenant_id', 64).notNullable().defaultTo('default');
        table.string('level', 16).notNullable().defaultTo('warning');
        table.string('type', 64).notNullable();
        table.string('title', 256).notNullable();
        table.text('message');
        table.string('status', 32).notNullable().defaultTo('open');
        table.string('source', 64).notNullable().defaultTo('system');
        table.jsonb('metadata');
        table.timestamp('triggered_at').defaultTo(db.fn.now());
        table.timestamp('resolved_at');
        table.integer('resolved_by').unsigned().references('id').inTable('users').onDelete('SET NULL');
        table.timestamps(true, true);
        table.index(['tenant_id', 'status', 'triggered_at']);
        table.index(['tenant_id', 'type', 'status']);
      });
    }

    const hasLlmCallLogsTable = await db.schema.hasTable('llm_call_logs');
    if (!hasLlmCallLogsTable) {
      console.log('[DB Init] Creating new `llm_call_logs` table...');
      await db.schema.createTable('llm_call_logs', (table) => {
        table.bigIncrements('id').primary();
        table.string('tenant_id', 64).notNullable().defaultTo('default');
        table.integer('user_id').unsigned().references('id').inTable('users').onDelete('SET NULL');
        table.string('feature', 64).notNullable().defaultTo('unknown');
        table.string('model', 128);
        table.string('status', 32).notNullable();
        table.integer('latency_ms');
        table.integer('prompt_tokens').notNullable().defaultTo(0);
        table.integer('completion_tokens').notNullable().defaultTo(0);
        table.integer('total_tokens').notNullable().defaultTo(0);
        table.string('request_id', 128);
        table.text('error_message');
        table.jsonb('metadata');
        table.timestamp('created_at').defaultTo(db.fn.now());
        table.index(['tenant_id', 'created_at']);
        table.index(['tenant_id', 'feature', 'created_at']);
        table.index(['tenant_id', 'status', 'created_at']);
      });
    }

    // 法律版本管理表(P0 法律时效性监控):记录每部法律的所有版本时间线
    const hasLawVersionsTable = await db.schema.hasTable('law_versions');
    if (!hasLawVersionsTable) {
        console.log('[DB Init] Creating new `law_versions` table...');
        await db.schema.createTable('law_versions', (table) => {
            table.increments('id').primary();
            table.string('title').notNullable();               // 法律名称
            table.string('version_label');                     // 版本标识(如 2020版 / 修正版)
            table.date('effective_date');                      // 施行日期
            table.integer('superseded_by');                    // 被替代关系:指向新版本 id
            table.string('status').defaultTo('现行');           // 现行 / 已修订 / 已废止
            table.text('source_url');                          // 源 URL
            table.text('raw_markdown');                        // 原始 Markdown
            table.timestamp('synced_at').defaultTo(db.fn.now()); // 同步时间
            table.unique(['title', 'version_label']);
        });
        console.log('[DB Init] New `law_versions` table created successfully.');
    }

    // 行业标准条款库表(P3 4.3):存储用户/公共标准条款,审查时自动对比
    // embedding 不在此表存,而是通过 vectorStore 入库到 vector_documents 表(source_type='standard_clause')
    const hasStandardClausesTable = await db.schema.hasTable('standard_clauses');
    if (!hasStandardClausesTable) {
        console.log('[DB Init] Creating new `standard_clauses` table...');
        await db.schema.createTable('standard_clauses', (table) => {
            table.increments('id').primary();
            table.string('category').notNullable();            // confidentiality/breach/ip/dispute/force_majeure/...
            table.string('title');                             // 条款标题
            table.text('clause_text').notNullable();           // 条款正文
            table.string('industry');                          // 互联网/制造业/央企/通用
            table.string('owner_type').defaultTo('private');   // private/public
            table.string('tenant_id', 64).notNullable().defaultTo('default');
            table.integer('owner_user_id');                    // private 时记录 owner
            table.jsonb('applicable_contract_types');          // ["service","nda",...]
            table.integer('version').defaultTo(1);             // 版本号
            table.jsonb('metadata');                           // 扩展元数据
            table.timestamp('created_at').defaultTo(db.fn.now());
            table.timestamp('updated_at').defaultTo(db.fn.now());
        });
        console.log('[DB Init] New `standard_clauses` table created successfully.');
    }
    await ensureColumn('standard_clauses', 'tenant_id', (table) => table.string('tenant_id', 64).notNullable().defaultTo('default'));

    // 审查模板管理表(P1 Task 3):存储审查模板的在线管理数据,支持 CRUD 与版本快照
    const hasReviewTemplatesTable = await db.schema.hasTable('review_templates');
    if (!hasReviewTemplatesTable) {
        console.log('[DB Init] Creating new `review_templates` table...');
        await db.schema.createTable('review_templates', (table) => {
            table.string('id', 64).primary();
            table.string('tenant_id', 64).notNullable().defaultTo('system');
            table.string('name', 128).notNullable();
            table.jsonb('contract_type_keywords').notNullable();
            table.jsonb('review_points').notNullable();
            table.jsonb('core_purposes').notNullable();
            table.jsonb('report_sections').notNullable();
            table.jsonb('prompt_rules').notNullable();
            table.text('typical_description');
            table.text('typical_description_embedding'); // 存 JSON 数组字符串,用于语义匹配
            table.boolean('is_active').defaultTo(true);
            table.boolean('is_system').defaultTo(false); // 系统模板(seed 导入)不可删除
            table.timestamp('created_at').defaultTo(db.fn.now());
            table.timestamp('updated_at').defaultTo(db.fn.now());
        });
        console.log('[DB Init] New `review_templates` table created successfully.');
    }
    await ensureColumn('review_templates', 'tenant_id', (table) => table.string('tenant_id', 64).notNullable().defaultTo('system'));

    // 模板版本快照表(P1 Task 3):每次编辑前写入当前状态快照,支持回滚
    const hasTemplateVersionsTable = await db.schema.hasTable('template_versions');
    if (!hasTemplateVersionsTable) {
        console.log('[DB Init] Creating new `template_versions` table...');
        await db.schema.createTable('template_versions', (table) => {
            table.increments('id').primary();
            table.string('template_id', 64).notNullable();
            table.integer('version').notNullable();
            table.jsonb('snapshot').notNullable(); // 编辑前的完整模板快照
            table.string('changed_by', 64);
            table.timestamp('created_at').defaultTo(db.fn.now());
            table.unique(['template_id', 'version']);
        });
        console.log('[DB Init] New `template_versions` table created successfully.');
    }

    await ensureVectorStore();
    console.log('[DB Init] Vector store tables created. Vector index will be seeded in background after server.listen.');

    // 法律时效性字段扩展:为 vector_documents 表追加 law_status/superseded_by/effective_date
    // 旧数据 law_status 默认 '现行',不破坏现有检索;此处 ensureColumn 幂等,与 vectorStore.js 内部 addColumn 互为兜底
    await ensureColumn('vector_documents', 'law_status', (table) => table.string('law_status').defaultTo('现行'));
    await ensureColumn('vector_documents', 'superseded_by', (table) => table.string('superseded_by'));
    await ensureColumn('vector_documents', 'effective_date', (table) => table.date('effective_date'));

  } catch (error) {
    console.error("[DB Init] FATAL: Failed to rebuild database schema:", error);
    process.exit(1); // Exit if we can't build the database
  }
}

// Rename the exported function for clarity
module.exports = resetAndRebuildDatabase; 
