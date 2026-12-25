-- Which tables the copy knows, as the load reads them. export.sql carries the same lines.

-- The records to copy: the ones the migration wrote and has not removed. Change this to choose others.
\set selected 'SELECT gen2_id FROM migration.migrated_record WHERE removed_run_id IS NULL'

-- The register tables, parents first
\set register_tables '{g2p_register_households,g2p_register_farmers,g2p_register_household_members,g2p_register_farmer_phones,g2p_register_lands,g2p_register_crops,g2p_register_livestocks,g2p_register_farm_inputs,g2p_register_membership_details}'

-- Everything that is copied, in the order it is written
\set copy_tables '{g2p_register_households,g2p_register_farmers,g2p_register_household_members,g2p_register_farmer_phones,g2p_register_lands,g2p_register_crops,g2p_register_livestocks,g2p_register_farm_inputs,g2p_register_membership_details,g2p_register_history_households,g2p_register_history_farmers,g2p_register_history_household_members,g2p_register_history_farmer_phones,g2p_register_history_lands,g2p_register_history_crops,g2p_register_history_livestocks,g2p_register_history_farm_inputs,g2p_register_history_membership_details,g2p_register_scores,g2p_register_score_history,g2p_register_section_completion_score}'

-- Holds rows about a record, and is left out on purpose. Intake form tables (g2p_intake_form_*) too.
\set left_tables '{g2p_register_change_requests,g2p_register_section_documents,g2p_register_document_history,g2p_functional_id_generation_queue,g2p_completion_score_computation_queue,g2p_score_compute_queue,g2p_register_export_data_queue,outgoing_raw_data,deduplication_register_results}'

-- References to files that are not copied, and to change requests that are not copied: written empty
\set empty_columns '{record_image_document_id,certificate_storage_id,change_request_id}'

-- Not compared: the emptied columns, and what the app derives from one of them
\set skip_columns '{record_image_document_id,certificate_storage_id,change_request_id,certificate_provided}'
