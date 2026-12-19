"""Oracle indexes for the Open WebUI 0.14.1 baseline (upstream 7d2f4b9c1e60)."""

from alembic import op

revision = 'owui_0002'
down_revision = 'owui_0001'
branch_labels = None
depends_on = None

# Frozen DDL. Future model changes require a new revision.
DDL = (
    """
    CREATE INDEX chat_message_chat_parent_idx ON chat_message (chat_id, parent_id)
    """,
    """
    CREATE INDEX chat_message_chat_role_done_idx ON chat_message (chat_id, role, done)
    """,
    """
    CREATE INDEX chat_message_model_created_idx ON chat_message (model_id, created_at)
    """,
    """
    CREATE INDEX chat_message_user_created_idx ON chat_message (user_id, created_at)
    """,
    """
    CREATE INDEX folder_id_idx ON chat (folder_id)
    """,
    """
    CREATE INDEX folder_id_user_id_idx ON chat (folder_id, user_id)
    """,
    """
    CREATE INDEX idx_auth_session_expires ON auth_session (expires_at)
    """,
    """
    CREATE INDEX idx_auth_session_user ON auth_session (user_id)
    """,
    """
    CREATE INDEX idx_oauth_session_expires_at ON oauth_session (expires_at)
    """,
    """
    CREATE INDEX idx_oauth_session_user_id ON oauth_session (user_id)
    """,
    """
    CREATE INDEX idx_oauth_session_user_provider ON oauth_session (user_id, provider)
    """,
    """
    CREATE INDEX is_global_idx ON function (is_global)
    """,
    """
    CREATE INDEX ix_artifact_folder_id ON artifact (folder_id)
    """,
    """
    CREATE INDEX ix_artifact_history_artifact_id ON artifact_history (artifact_id)
    """,
    """
    CREATE INDEX ix_artifact_user_id ON artifact (user_id)
    """,
    """
    CREATE INDEX ix_automation_next_run ON automation (next_run_at)
    """,
    """
    CREATE INDEX ix_automation_run_aid_created ON automation_run (automation_id, created_at)
    """,
    """
    CREATE INDEX ix_automation_run_automation_id ON automation_run (automation_id)
    """,
    """
    CREATE INDEX ix_automation_user_folder ON automation (user_id, folder_id)
    """,
    """
    CREATE INDEX ix_calendar_event_alert_at ON calendar_event (alert_at)
    """,
    """
    CREATE INDEX ix_calendar_event_attendee_user ON calendar_event_attendee (user_id, status)
    """,
    """
    CREATE INDEX ix_calendar_event_calendar ON calendar_event (calendar_id, start_at)
    """,
    """
    CREATE INDEX ix_calendar_event_user_date ON calendar_event (user_id, start_at)
    """,
    """
    CREATE INDEX ix_calendar_user ON calendar (user_id)
    """,
    """
    CREATE INDEX ix_canvas_folder_id ON canvas (folder_id)
    """,
    """
    CREATE INDEX ix_canvas_user_id ON canvas (user_id)
    """,
    """
    CREATE INDEX ix_chat_created_at ON chat (created_at)
    """,
    """
    CREATE INDEX ix_chat_message_chat_id ON chat_message (chat_id)
    """,
    """
    CREATE INDEX ix_chat_message_created_at ON chat_message (created_at)
    """,
    """
    CREATE INDEX ix_chat_message_model_id ON chat_message (model_id)
    """,
    """
    CREATE INDEX ix_chat_message_user_id ON chat_message (user_id)
    """,
    """
    CREATE INDEX ix_chat_task_id ON chat (task_id)
    """,
    """
    CREATE INDEX ix_chat_updated_at ON chat (updated_at)
    """,
    """
    CREATE INDEX ix_chat_user_id ON chat (user_id)
    """,
    """
    CREATE INDEX ix_chat_view_state_chat_id ON chat_view_state (chat_id)
    """,
    """
    CREATE INDEX ix_comment_parent ON "comment" (parent_id, created_at, id)
    """,
    """
    CREATE INDEX ix_comment_reaction_comment_id ON comment_reaction (comment_id)
    """,
    """
    CREATE INDEX ix_comment_resource ON "comment" (resource_type, resource_id, parent_id, created_at, id)
    """,
    """
    CREATE INDEX ix_comment_target ON "comment" (resource_type, resource_id, target_type, target_id)
    """,
    """
    CREATE INDEX ix_file_created_at ON "file" (created_at)
    """,
    """
    CREATE INDEX ix_file_user_id ON "file" (user_id)
    """,
    """
    CREATE INDEX ix_folder_view_state_folder_id ON folder_view_state (folder_id)
    """,
    """
    CREATE INDEX ix_function_history_function_id ON function_history (function_id)
    """,
    """
    CREATE INDEX ix_function_user_id ON function (user_id)
    """,
    """
    CREATE INDEX ix_group_member_user_id_group_id ON group_member (user_id, group_id)
    """,
    """
    CREATE INDEX ix_group_parent_group_id ON "group" (parent_group_id)
    """,
    """
    CREATE INDEX ix_knowledge_directory_knowledge_id ON knowledge_directory (knowledge_id)
    """,
    """
    CREATE INDEX ix_knowledge_directory_parent_id ON knowledge_directory (parent_id)
    """,
    """
    CREATE INDEX ix_knowledge_file_directory_id ON knowledge_file (directory_id)
    """,
    """
    CREATE INDEX ix_memory_id_user_id ON memory (id, user_id)
    """,
    """
    CREATE INDEX ix_memory_type ON memory (type)
    """,
    """
    CREATE INDEX ix_memory_user_id ON memory (user_id)
    """,
    """
    CREATE INDEX ix_memory_user_id_folder_id ON memory (user_id, folder_id)
    """,
    """
    CREATE INDEX ix_message_channel_parent_created ON message (channel_id, parent_id, created_at)
    """,
    """
    CREATE INDEX ix_message_parent_id ON message (parent_id)
    """,
    """
    CREATE INDEX ix_message_reaction_message_id ON message_reaction (message_id)
    """,
    """
    CREATE INDEX ix_model_history_model_id ON model_history (model_id)
    """,
    """
    CREATE INDEX ix_note_folder_id ON note (folder_id)
    """,
    """
    CREATE INDEX ix_note_history_note_id_page_id_created_at ON note_history (note_id, page_id, created_at)
    """,
    """
    CREATE INDEX ix_note_link_source_note_id ON note_link (source_note_id)
    """,
    """
    CREATE INDEX ix_note_link_target ON note_link (target_note_id, target_page_id)
    """,
    """
    CREATE INDEX ix_notification_object ON notification (object_type, object_id)
    """,
    """
    CREATE INDEX ix_notification_resource ON notification (resource_type, resource_id)
    """,
    """
    CREATE INDEX ix_notification_user_created ON notification (user_id, created_at, id)
    """,
    """
    CREATE INDEX ix_prompt_history_prompt_id ON prompt_history (prompt_id)
    """,
    """
    CREATE INDEX ix_prompt_user_id ON "prompt" (user_id)
    """,
    """
    CREATE INDEX ix_resource_pin_resource ON resource_pin (resource_type, resource_id)
    """,
    """
    CREATE INDEX ix_resource_tag_user_id_tag_id ON resource_tag (user_id, tag_id)
    """,
    """
    CREATE INDEX ix_skill_history_skill_id ON skill_history (skill_id)
    """,
    """
    CREATE INDEX ix_tag_name ON tag (name)
    """,
    """
    CREATE INDEX ix_tag_user_id ON tag (user_id)
    """,
    """
    CREATE INDEX ix_task_assignee_id ON task (assignee_id)
    """,
    """
    CREATE INDEX ix_task_history_task_id_created_at ON task_history (task_id, created_at)
    """,
    """
    CREATE INDEX ix_task_user_id ON task (user_id)
    """,
    """
    CREATE INDEX ix_team_member_user_id_team_id ON team_member (user_id, team_id)
    """,
    """
    CREATE INDEX ix_team_parent_id ON team (parent_id)
    """,
    """
    CREATE INDEX ix_tool_created_at ON tool (created_at)
    """,
    """
    CREATE INDEX ix_tool_history_tool_id ON tool_history (tool_id)
    """,
    """
    CREATE INDEX ix_tool_user_id ON tool (user_id)
    """,
    """
    CREATE INDEX timer_at_idx ON chat (timer_at)
    """,
    """
    CREATE INDEX updated_at_user_id_idx ON chat (updated_at, user_id)
    """,
    """
    CREATE INDEX user_id_archived_idx ON chat (user_id, archived)
    """,
    """
    CREATE INDEX user_id_folder_unread_idx ON chat (user_id, folder_id, archived, updated_at, last_read_at, id)
    """,
    """
    CREATE INDEX user_id_pinned_idx ON chat (user_id, pinned)
    """,
    """
    CREATE INDEX user_id_timer_at_idx ON chat (user_id, timer_at)
    """,
    """
    CREATE INDEX user_id_updated_at_id_idx ON chat (user_id, updated_at DESC, id)
    """,
    """
    CREATE UNIQUE INDEX ix_prompt_command ON "prompt" (command)
    """,
)


def upgrade():
    missing = op.get_context().opts['missing_indexes']
    # Oracle DDL commits each index. Resume an interrupted index phase by
    # name, then validate definitions before committing the head revision.
    connection = op.get_bind()
    existing = set(connection.exec_driver_sql('SELECT index_name FROM user_indexes').scalars())
    for statement in DDL:
        name = statement.split(' INDEX ', 1)[1].split()[0].upper()
        if name not in existing and (missing is None or name in missing):
            connection.exec_driver_sql(statement.strip())


def downgrade():
    raise RuntimeError('Oracle baseline downgrade is unsupported. Restore a verified backup.')
